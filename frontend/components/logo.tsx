export function Logo({ className }: { className?: string }) {
  return (
    <span className={className}>
      <span className="flex items-center gap-2.5">
        <svg viewBox="0 0 32 32" className="size-7" aria-hidden fill="none" strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.6}>
          <path d="M6 25 16 6l10 19" stroke="var(--color-foreground)" />
          <path d="m9.5 20.5 4.5-4 3.5 2.2 5.5-5.5" stroke="var(--color-primary)" />
        </svg>
        <span className="text-base font-semibold tracking-tight">
          Atlas <span className="text-primary">AI</span>
        </span>
      </span>
    </span>
  );
}
