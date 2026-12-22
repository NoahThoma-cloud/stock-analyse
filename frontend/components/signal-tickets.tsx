import Link from "next/link";
import type { SignalOut } from "@/lib/api-types";
import { TF_LONG } from "@/lib/format";
import { signalPhrase, trackText } from "@/lib/story";
import { cn } from "@/lib/utils";
import { DotField } from "./dots/dot-field";
import { chartHref } from "./market";

/** Farbe nach Richtung, das zweite Signal derselben Richtung etwas heller. */
const TINTS: Record<string, [string, string]> = { short: ["bg-ember", "bg-blush"], long: ["bg-ice", "bg-[#e8f2f7]"], neutral: ["bg-white", "bg-[#dfe0e0]"] };

function Ticket({ signal, tint, className }: { signal: SignalOut; tint: string; className?: string }) {
  return (
    <Link href={chartHref(signal.symbol, signal.timeframe)} title={`Chart mit ${TF_LONG[signal.timeframe]} je Kerze öffnen`} className={cn("group min-w-0 rounded-[14px] text-black", className)}>
      <article className={cn("ticket flex h-full rounded-[14px] transition-[filter] group-hover:brightness-110", tint)}>
        <div className="min-w-0 flex-1 px-5 py-4.5">
          <h3 className="text-xl leading-6 font-semibold tracking-tight">{signalPhrase(signal)}</h3>
          <p className="mt-2 text-sm text-[#34373a]">
            Qualität {signal.quality} von 100, {trackText(signal)}{signal.is_demo && <b className="font-semibold">, Demo-Daten</b>}
          </p>
        </div>
        <div className="grid w-[104px] shrink-0 place-items-center border-l-2 border-dashed border-black/30">
          <DotField total={100} used={signal.quality} columns={10} gap={7} radius={2.5} fill="#000" rest="rgb(0 0 0 / 0.17)" />
        </div>
      </article>
    </Link>
  );
}

/** Signale als versetzte Abrisse, zwei je Reihe. */
export function SignalTickets({ signals }: { signals: SignalOut[] }) {
  const count: Record<string, number> = {};
  const items = signals.map((s) => {
    const nth = (count[s.direction] = (count[s.direction] ?? 0) + 1);
    return <Ticket key={s.id ?? `${s.symbol}-${s.kind}`} signal={s} tint={(TINTS[s.direction] ?? TINTS.neutral!)[(nth - 1) % 2]!} className={["lg:flex-[0_1_33rem]", "lg:flex-[0_1_29rem]"][signals.indexOf(s) % 2]} />;
  });
  return (
    <div className="mx-auto grid max-w-[1440px] gap-3.5 px-5">
      <div className="flex flex-col gap-3.5 lg:ml-[27%] lg:flex-row">{items.slice(0, 2)}</div>
      {items.length > 2 && <div className="flex flex-col gap-3.5 lg:ml-[max(0px,calc((100%-1120px)/2))] lg:flex-row">{items.slice(2)}</div>}
    </div>
  );
}
