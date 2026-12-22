import { CircleAlert, type LucideIcon, RotateCw } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { errorText } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "./button";

const tones = {
  neutral: "border-line text-muted-foreground",
  up: "border-up/40 bg-up/10 text-up",
  down: "border-down/40 bg-down/10 text-down",
  warning: "border-warning/40 bg-warning/10 text-warning",
  info: "border-info/40 bg-info/10 text-info",
};
export type Tone = keyof typeof tones;

export const Badge = ({ tone = "neutral", className, ...props }: ComponentProps<"span"> & { tone?: Tone }) => (
  <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-2xs font-medium [&_svg]:size-3", tones[tone], className)} {...props} />
);

export const Skeleton = ({ className }: { className?: string }) => <div className={cn("animate-pulse rounded bg-raised", className)} aria-hidden />;

export const Loading = ({ rows = 4, className }: { rows?: number; className?: string }) => (
  <div className={cn("flex flex-col gap-2.5", className)} role="status" aria-label="Wird geladen">
    {Array.from({ length: rows }, (_, i) => (
      <Skeleton key={i} className="h-8" />
    ))}
  </div>
);

export function Empty({ icon: Icon, title, children, className }: { icon?: LucideIcon; title: string; children?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center gap-2 px-6 py-10 text-center", className)}>
      {Icon && <Icon className="size-5 text-muted-foreground" aria-hidden />}
      <p className="font-medium">{title}</p>
      {children && <div className="flex max-w-md flex-col items-center gap-3 text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export function ErrorNote({ error, retry, className }: { error: unknown; retry?: () => void; className?: string }) {
  return (
    <div role="alert" className={cn("flex flex-wrap items-center gap-3 rounded-md border border-destructive/40 bg-destructive/8 px-3 py-2.5 text-sm", className)}>
      <CircleAlert className="size-4 shrink-0 text-destructive" aria-hidden />
      <span className="min-w-0 flex-1">{errorText(error)}</span>
      {retry && (
        <Button size="sm" variant="ghost" onClick={retry}>
          <RotateCw /> Erneut laden
        </Button>
      )}
    </div>
  );
}

/** Zustandsweiche für Abfragen: Laden, Fehler oder Inhalt. Vorhandene Daten bleiben bei Fehlern sichtbar. */
export function Load<T>({
  query,
  rows,
  children,
}: {
  query: { data: T | undefined; error: Error | null; refetch: () => unknown };
  rows?: number;
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) return <ErrorNote error={query.error} retry={() => void query.refetch()} />;
  return <Loading rows={rows} />;
}

export const Table = ({ className, ...props }: ComponentProps<"table">) => (
  <div className="scroll-thin overflow-x-auto">
    <table className={cn("w-full border-collapse text-sm", className)} {...props} />
  </div>
);
export const Th = ({ className, right, ...props }: ComponentProps<"th"> & { right?: boolean }) => (
  <th scope="col" className={cn("whitespace-nowrap px-3 py-2 text-xs font-medium text-muted-foreground first:pl-4 last:pr-4 max-sm:px-1.5", right ? "text-right" : "text-left", className)} {...props} />
);
export const Td = ({ className, right, ...props }: ComponentProps<"td"> & { right?: boolean }) => (
  <td className={cn("border-t px-3 py-2.5 first:pl-4 last:pr-4 max-sm:px-1.5", right && "num text-right", className)} {...props} />
);
/** Bündige Tabelle am Kartenrand. */
export const TableWrap = ({ children }: { children: ReactNode }) => <div className="overflow-hidden rounded-b-lg">{children}</div>;

export function Segments<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
}: {
  value: T;
  onChange: (value: T) => void;
  options: readonly (readonly [T, ReactNode])[];
  label: string;
  className?: string;
}) {
  return (
    <div role="group" aria-label={label} className={cn("inline-flex max-w-full overflow-x-auto rounded-md border border-line bg-background p-0.5", className)}>
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={cn("whitespace-nowrap rounded px-2.5 py-1 text-xs font-medium", value === key ? "bg-line text-foreground" : "text-muted-foreground hover:text-foreground")}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

export function PageHeader({ title, children, description }: { title: string; children?: ReactNode; description?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}
