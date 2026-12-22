"use client";

import { type ComponentProps, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { number, parseNumber, toInput } from "@/lib/format";
import { cn } from "@/lib/utils";

const control =
  "h-9 w-full rounded-md border border-line bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground/70 hover:border-muted-foreground/50 disabled:cursor-not-allowed disabled:opacity-60 aria-invalid:border-destructive";

export const Input = ({ className, ...props }: ComponentProps<"input">) => <input className={cn(control, className)} {...props} />;

export const Textarea = ({ className, ...props }: ComponentProps<"textarea">) => (
  <textarea className={cn(control, "h-auto min-h-20 resize-y py-2", className)} {...props} />
);

export const Select = ({ className, ...props }: ComponentProps<"select">) => <select className={cn(control, "pr-8", className)} {...props} />;

interface FieldProps {
  label: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  className?: string;
  children: (id: string, describedBy: string | undefined) => ReactNode;
}

export function Field({ label, hint, error, className, children }: FieldProps) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      {children(id, note ? `${id}-note` : undefined)}
      {note && (
        <p id={`${id}-note`} className={cn("text-xs", error ? "text-destructive" : "text-muted-foreground")}>
          {note}
        </p>
      )}
    </div>
  );
}

interface NumberFieldProps {
  label: ReactNode;
  value: number | null;
  onChange: (value: number | null) => void;
  unit?: string;
  hint?: ReactNode;
  error?: ReactNode;
  placeholder?: string;
  required?: boolean;
  disabled?: boolean;
  className?: string;
}

/** Zahlenfeld für deutsche und englische Schreibweise. Mehrdeutige Eingaben werden sichtbar aufgelöst. */
export function NumberField({ label, value, onChange, unit, hint, error, className, ...props }: NumberFieldProps) {
  const [text, setText] = useState(() => toInput(value));
  const sent = useRef(value);
  useEffect(() => {
    // Nur Änderungen von außen übernehmen, nicht die eigene Eingabe umformatieren.
    if (value !== sent.current) {
      sent.current = value;
      setText(toInput(value));
    }
  }, [value]);
  const parsed = parseNumber(text);
  const invalid = text.trim() !== "" && parsed.value === null;
  const reading = parsed.ambiguous ? `Gelesen als ${number(parsed.value, 6)}` : null;
  return (
    <Field label={label} hint={reading ?? hint} error={invalid ? "Bitte eine Zahl eingeben." : error} className={className}>
      {(id, describedBy) => (
        <div className="relative">
          <Input
            id={id}
            inputMode="decimal"
            autoComplete="off"
            className={cn("num", unit && "pr-12")}
            value={text}
            aria-invalid={invalid || !!error || undefined}
            aria-describedby={describedBy}
            onChange={(e) => {
              setText(e.target.value);
              const next = e.target.value.trim() === "" ? null : parseNumber(e.target.value).value;
              sent.current = next;
              onChange(next);
            }}
            {...props}
          />
          {unit && <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs text-muted-foreground">{unit}</span>}
        </div>
      )}
    </Field>
  );
}
