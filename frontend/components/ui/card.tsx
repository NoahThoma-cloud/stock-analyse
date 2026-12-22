import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Card({ className, ...props }: ComponentProps<"section">) {
  return <section className={cn("min-w-0 rounded-lg border border-line bg-card", className)} {...props} />;
}

interface HeaderProps {
  title: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  className?: string;
}

export function CardHeader({ title, hint, actions, className }: HeaderProps) {
  return (
    <header className={cn("flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 pt-4 pb-3 sm:px-6", className)}>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2.5">
        <h2 className="text-lg leading-6 font-semibold tracking-tight">{title}</h2>
        {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </header>
  );
}

export const CardBody = ({ className, ...props }: ComponentProps<"div">) => <div className={cn("px-5 pb-5 sm:px-6 sm:pb-6", className)} {...props} />;
