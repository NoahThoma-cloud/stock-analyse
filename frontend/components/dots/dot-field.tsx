import { cn } from "@/lib/utils";

interface Props {
  /** Alle Punkte des Felds und wie viele davon belegt sind, von unten gefüllt. */
  total: number;
  used: number;
  columns: number;
  gap?: number;
  radius?: number;
  className?: string;
  fill?: string;
  rest?: string;
}

const run = (from: number, to: number, columns: number, rows: number, gap: number) => {
  let d = "";
  for (let i = from; i < to; i++) d += `M${(i % columns) * gap + gap / 2} ${(rows - 1 - Math.floor(i / columns)) * gap + gap / 2}h.01`;
  return d;
};

/** Menge als Feld aus Punkten. Die Zahl steht immer daneben, das Bild ist für Vorleseprogramme stumm. */
export function DotField({ total, used, columns, gap = 10, radius = 3.4, className, fill = "currentColor", rest = "var(--color-idle)" }: Props) {
  const all = Math.max(total, used);
  const rows = Math.max(1, Math.ceil(all / columns));
  return (
    <svg viewBox={`0 0 ${columns * gap} ${rows * gap}`} width={columns * gap} aria-hidden fill="none" strokeLinecap="round" strokeWidth={radius * 2} className={cn("block h-auto max-w-full", className)}>
      <path d={run(used, all, columns, rows, gap)} stroke={rest} />
      <path d={run(0, used, columns, rows, gap)} stroke={fill} />
    </svg>
  );
}
