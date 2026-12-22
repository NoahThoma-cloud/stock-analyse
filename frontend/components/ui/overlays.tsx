"use client";

import { X } from "lucide-react";
import { Dialog as D, DropdownMenu as M, Popover as P, Switch as S, Tabs as T, Tooltip as Tt } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/utils";

interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function Dialog({ open, onOpenChange, title, description, children, className }: DialogProps) {
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-50 bg-black/75" />
        <D.Content
          aria-describedby={description ? undefined : ""}
          className={cn(
            "scroll-thin fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100dvh-2rem)] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 flex-col overflow-y-auto rounded-lg border border-line bg-popover shadow-2xl shadow-black/50",
            className,
          )}
        >
          <div className="flex items-start justify-between gap-4 px-6 pt-5 pb-4">
            <div>
              <D.Title className="text-xl font-medium tracking-tight">{title}</D.Title>
              {description && <D.Description className="mt-1.5 text-sm text-muted-foreground">{description}</D.Description>}
            </div>
            <D.Close className="-mr-2 rounded-full p-2 text-muted-foreground hover:bg-raised hover:text-foreground" aria-label="Schließen">
              <X className="size-4" />
            </D.Close>
          </div>
          <div className="px-6 pb-6">{children}</div>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

export const Tabs = T.Root;
export const TabsContent = T.Content;

/** Unterstrichene Reiter für Seitenabschnitte. */
export const TabsList = ({ className, ...props }: ComponentProps<typeof T.List>) => (
  <T.List className={cn("scroll-thin flex gap-4 overflow-x-auto border-b", className)} {...props} />
);
export const TabsTrigger = ({ className, ...props }: ComponentProps<typeof T.Trigger>) => (
  <T.Trigger
    className={cn(
      "-mb-px whitespace-nowrap rounded-t-sm border-b-2 border-transparent px-1 outline-offset-[-2px] py-3 text-sm text-muted-foreground hover:text-foreground data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-foreground",
      className,
    )}
    {...props}
  />
);

export const TooltipProvider = ({ children }: { children: ReactNode }) => <Tt.Provider delayDuration={200}>{children}</Tt.Provider>;

/** Zusatzinformation bei Hover und Tastaturfokus. */
export function Tip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return (
    <Tt.Root>
      <Tt.Trigger asChild>{children}</Tt.Trigger>
      <Tt.Portal>
        <Tt.Content sideOffset={6} collisionPadding={12} className="z-60 max-w-72 rounded-md border border-line bg-popover px-3.5 py-2.5 text-xs leading-relaxed shadow-xl shadow-black/40">
          {content}
        </Tt.Content>
      </Tt.Portal>
    </Tt.Root>
  );
}

export function Popover({ trigger, children, className, align = "end" }: { trigger: ReactNode; children: ReactNode; className?: string; align?: "start" | "end" }) {
  return (
    <P.Root>
      <P.Trigger asChild>{trigger}</P.Trigger>
      <P.Portal>
        <P.Content
          align={align}
          sideOffset={8}
          collisionPadding={12}
          className={cn("scroll-thin z-50 max-h-[70dvh] w-88 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-lg border border-line bg-popover shadow-xl shadow-black/50", className)}
        >
          {children}
        </P.Content>
      </P.Portal>
    </P.Root>
  );
}

export const Menu = M.Root;
export const MenuTrigger = M.Trigger;
export const MenuContent = ({ className, ...props }: ComponentProps<typeof M.Content>) => (
  <M.Portal>
    <M.Content sideOffset={6} collisionPadding={12} align="end" className={cn("z-50 min-w-52 rounded-lg border border-line bg-popover p-1.5 text-sm shadow-xl shadow-black/50", className)} {...props} />
  </M.Portal>
);
export const MenuItem = ({ className, ...props }: ComponentProps<typeof M.Item>) => (
  <M.Item
    className={cn(
      "flex cursor-pointer items-center gap-2.5 rounded-md px-3 py-2 outline-none select-none data-disabled:cursor-not-allowed data-disabled:opacity-50 data-highlighted:bg-raised [&_svg]:size-4 [&_svg]:text-muted-foreground",
      className,
    )}
    {...props}
  />
);

export function Switch({ label, ...props }: ComponentProps<typeof S.Root> & { label: string }) {
  return (
    <S.Root aria-label={label} className="relative h-5 w-9 shrink-0 rounded-full border border-control bg-background transition-colors data-[state=checked]:border-primary data-[state=checked]:bg-primary" {...props}>
      <S.Thumb className="block size-3.5 translate-x-0.5 rounded-full bg-muted-foreground transition-transform data-[state=checked]:translate-x-4.5 data-[state=checked]:bg-primary-foreground" />
    </S.Root>
  );
}
