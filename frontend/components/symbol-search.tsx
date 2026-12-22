"use client";

import { Search } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { Instrument } from "@/lib/api-types";
import { errorText } from "@/lib/api";
import { ASSET_LABEL } from "@/lib/format";
import { useMarkets, useSearch } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Field, Input } from "./ui/field";
import { Dialog } from "./ui/overlays";

function useDebounced(value: string, ms: number) {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setOut(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return out;
}

interface ResultsProps {
  term: string;
  onPick: (instrument: Instrument) => void;
  inputId?: string;
  autoFocus?: boolean;
  onTerm: (term: string) => void;
  placeholder?: string;
  floating?: boolean;
}

/** Suchfeld mit Trefferliste, vollständig per Tastatur bedienbar. */
function Combobox({ term, onTerm, onPick, inputId, autoFocus, placeholder, floating }: ResultsProps) {
  const listId = useId();
  const [open, setOpen] = useState(!floating);
  const [active, setActive] = useState(0);
  const query = useDebounced(term.trim(), 180);
  const search = useSearch(query);
  const markets = useMarkets();
  const items = query ? (search.data ?? []) : (markets.data ?? []).map((m) => m.instrument).slice(0, 12);
  const box = useRef<HTMLUListElement>(null);
  useEffect(() => setActive(0), [query]);
  // Mit Klammern: scrollIntoView gibt in neuen Browsern ein Promise zurück, das React sonst als Aufräumfunktion aufruft.
  useEffect(() => {
    box.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const pick = (item: Instrument | undefined) => {
    if (!item) return;
    onPick(item);
    if (floating) setOpen(false);
  };
  // Enter vor dem Ergebnis: warten, statt einen Treffer der vorigen Eingabe zu nehmen.
  const settled = term.trim() === query && (!query || !(search.isPending || search.isPlaceholderData));
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    if (!entered || !settled) return;
    setEntered(false);
    pick(items[0]);
  }, [entered, settled]); // eslint-disable-line react-hooks/exhaustive-deps
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      setActive((i) => Math.max(0, Math.min(items.length - 1, i + (e.key === "ArrowDown" ? 1 : -1))));
    } else if (e.key === "Enter" && open) {
      e.preventDefault();
      if (settled) pick(items[active]);
      else setEntered(true);
    } else if (e.key === "Escape" && floating && open) {
      e.stopPropagation();
      setOpen(false);
    }
  };
  return (
    <div className="relative">
      <Search className="pointer-events-none absolute top-2.5 left-3 size-4 text-muted-foreground" aria-hidden />
      <Input
        id={inputId}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open && items[active] ? `${listId}-${active}` : undefined}
        aria-label={inputId ? undefined : "Instrument suchen"}
        autoFocus={autoFocus}
        autoComplete="off"
        className="pl-9"
        placeholder={placeholder ?? "Name oder Symbol"}
        value={term}
        onChange={(e) => {
          onTerm(e.target.value);
          setEntered(false);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => floating && setTimeout(() => setOpen(false), 120)}
        onKeyDown={onKeyDown}
      />
      {open && (
        <ul
          ref={box}
          id={listId}
          role="listbox"
          aria-label="Treffer"
          className={cn("scroll-thin mt-2 max-h-80 overflow-y-auto", floating && "absolute inset-x-0 z-50 mt-1 max-h-64 rounded-md border border-line bg-popover p-1.5 shadow-xl shadow-black/50")}
        >
          {items.map((item, i) => (
            <li
              key={item.symbol}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(item);
              }}
              className={cn("flex cursor-pointer items-center justify-between gap-4 rounded-md px-3 py-2", i === active && "bg-line/60")}
            >
              <span className="min-w-0">
                <span className="block truncate font-medium">{item.name}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {[item.symbol, item.exchange, item.currency].filter(Boolean).join(", ")}
                </span>
              </span>
              <span className="shrink-0 text-xs text-muted-foreground">{ASSET_LABEL[item.asset_class]}</span>
            </li>
          ))}
          {query && !items.length && (
            <li className="px-3 py-3 text-sm text-muted-foreground">
              {search.isFetching ? "Suche läuft …" : search.error ? errorText(search.error) : "Keine Treffer. Weitere Werte sind mit einem Twelve-Data-Schlüssel suchbar."}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

export function SearchDialog({ open, onOpenChange, onPick }: { open: boolean; onOpenChange: (open: boolean) => void; onPick: (instrument: Instrument) => void }) {
  const [term, setTerm] = useState("");
  useEffect(() => {
    if (open) setTerm("");
  }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Instrument suchen" className="top-24 translate-y-0">
      <Combobox term={term} onTerm={setTerm} autoFocus onPick={onPick} />
    </Dialog>
  );
}

export function SymbolField({ label = "Instrument", value, onChange, hint, className }: { label?: ReactNode; value: Instrument | null; onChange: (instrument: Instrument | null) => void; hint?: ReactNode; className?: string }) {
  const [term, setTerm] = useState(value?.name ?? "");
  useEffect(() => setTerm(value?.name ?? ""), [value]);
  return (
    <Field label={label} hint={value ? `${value.symbol}, Handel in ${value.currency}` : hint} className={className}>
      {(id) => (
        <Combobox
          floating
          inputId={id}
          term={term}
          onPick={onChange}
          onTerm={(next) => {
            setTerm(next);
            if (value) onChange(null);
          }}
        />
      )}
    </Field>
  );
}
