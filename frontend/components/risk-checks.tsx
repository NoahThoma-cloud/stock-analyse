import { CircleCheck, OctagonX, TriangleAlert } from "lucide-react";
import type { RiskCheck } from "@/lib/api-types";
import { percent } from "@/lib/format";

const ICONS = {
  block: [OctagonX, "text-down", "Blockiert"],
  warn: [TriangleAlert, "text-warning", "Hinweis"],
  ok: [CircleCheck, "text-up", "In Ordnung"],
} as const;

export function RiskChecks({ check }: { check: RiskCheck }) {
  const order = { block: 0, warn: 1, ok: 2 } as Record<string, number>;
  return (
    <div>
      <ul className="flex flex-col gap-2 text-sm">
        {[...check.checks]
          .sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3))
          .map((item) => {
            const [Icon, tone, label] = ICONS[item.severity as keyof typeof ICONS] ?? ICONS.warn;
            return (
              <li key={item.code} className="flex items-start gap-2">
                <Icon className={`mt-0.5 size-4 shrink-0 ${tone}`} aria-label={label} />
                <span>{item.message}</span>
              </li>
            );
          })}
      </ul>
      <p className="mt-3 text-xs text-muted-foreground">Offenes Risiko im Depot nach diesem Trade: {percent(check.open_risk_pct_after)}</p>
    </div>
  );
}
