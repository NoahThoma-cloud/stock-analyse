"use client";

import { useMemo, useState } from "react";
import { DotField } from "@/components/dots/dot-field";
import { Delta, LiveDelta, LivePrice, LiveQuality, SymbolLink, WatchButton } from "@/components/market";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/field";
import { Badge, Empty, Load, PageHeader, Segments, Table, Td, Th } from "@/components/ui/misc";
import type { MarketRow } from "@/lib/api-types";
import { ASSET_LABEL, compact, number, price } from "@/lib/format";
import { useMarkets, useWatchlist } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Sort = "name" | "change" | "volume";
const OPTIONS = [["all", "Alle"], ["stock", "Aktien"], ["etf", "ETFs"], ["crypto", "Krypto"], ["forex", "Devisen"]] as const;

/** Veränderung als Punktreihe: rechts von der Mitte gestiegen, links gefallen. */
function MoveDots({ value, step }: { value: number; step: number }) {
  const count = Math.max(1, Math.round(Math.abs(value) / step));
  const row = <DotField total={count} used={count} columns={count} gap={8} radius={2.7} />;
  return (
    <span className={cn("grid grid-cols-2 items-center", value >= 0 ? "text-up" : "text-down")} aria-hidden>
      <span className="flex h-5 items-center justify-end border-r border-line pr-1.5">{value < 0 && row}</span>
      <span className="pl-1.5">{value >= 0 && row}</span>
    </span>
  );
}

/** Was am stärksten gestiegen und gefallen ist, mit gemeinsamem Maßstab. */
function Movers({ up, down }: { up: MarketRow[]; down: MarketRow[] }) {
  const rows = [...up, ...down];
  const most = Math.max(...rows.map((r) => Math.abs(r.quote?.change_pct ?? 0)));
  const step = [0.1, 0.2, 0.5, 1, 2, 5].find((s) => most / s <= 24) ?? 10;
  return (
    <section>
      <h2 className="text-lg font-semibold tracking-tight">Größte Bewegungen</h2>
      <p className="mt-1 text-muted-foreground">Ein Punkt steht für {number(step, 1)} Prozent, links gefallen, rechts gestiegen.</p>
      <ul className="mt-5">
        {rows.map((r) => (
          <li key={r.instrument.symbol} className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_5.5rem] items-center gap-x-4 border-t py-2.5 max-sm:grid-cols-[minmax(0,1fr)_5.5rem]">
            <SymbolLink symbol={r.instrument.symbol} name={r.instrument.name} />
            <span className="max-sm:order-3 max-sm:col-span-2">
              <MoveDots value={r.quote?.change_pct ?? 0} step={step} />
            </span>
            <span className="flex flex-col items-end">
              <Delta value={r.quote?.change_pct} />
              {r.quote?.quality === "demo" && <span className="text-2xs text-info">Demo</span>}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const turnover = (r: MarketRow) => {
  const value = (r.quote?.price ?? 0) * (r.quote?.volume ?? 0);
  return `${value >= 1e6 ? compact(value) : number(value, 0)} €`;
};

function Turnover({ rows }: { rows: MarketRow[] }) {
  return (
    <section>
      <h2 className="text-lg font-semibold tracking-tight">Krypto nach Umsatz</h2>
      <p className="mt-1 text-muted-foreground">Gehandelt in 24 Stunden.</p>
      <ol className="mt-5">
        {rows.map((r) => (
          <li key={r.instrument.symbol} className="flex items-center justify-between gap-4 border-t py-2.5">
            <SymbolLink symbol={r.instrument.symbol} name={r.instrument.name} />
            <span className="num font-medium">{turnover(r)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function Markets() {
  const markets = useMarkets();
  const watchlist = useWatchlist();
  const [kind, setKind] = useState<(typeof OPTIONS)[number][0]>("all");
  const [term, setTerm] = useState("");
  const [sort, setSort] = useState<Sort>("name");
  const watched = new Set(watchlist.data?.map((w) => w.instrument.symbol));
  const rows = useMemo(() => {
    const needle = term.trim().toLowerCase();
    const list = (markets.data ?? []).filter((r) => (kind === "all" || r.instrument.asset_class === kind) && (!needle || `${r.instrument.name} ${r.instrument.symbol}`.toLowerCase().includes(needle)));
    if (sort === "change") list.sort((a, b) => (b.quote?.change_pct ?? -Infinity) - (a.quote?.change_pct ?? -Infinity));
    if (sort === "volume") list.sort((a, b) => (b.quote?.volume ?? 0) * (b.quote?.price ?? 0) - (a.quote?.volume ?? 0) * (a.quote?.price ?? 0));
    return list;
  }, [markets.data, kind, term, sort]);
  const ranked = useMemo(() => (markets.data ?? []).filter((r) => r.quote?.change_pct != null && r.instrument.asset_class !== "forex").sort((a, b) => b.quote!.change_pct! - a.quote!.change_pct!), [markets.data]);
  const byVolume = useMemo(() => (markets.data ?? []).filter((r) => r.instrument.asset_class === "crypto" && r.quote).sort((a, b) => b.quote!.price * (b.quote!.volume ?? 0) - a.quote!.price * (a.quote!.volume ?? 0)), [markets.data]);

  return (
    <>
      <PageHeader title="Märkte" description="Aktien, ETFs, Kryptowährungen und Devisen auf einen Blick. Weitere Werte findest du über die Suche." />
      {ranked.length > 5 && (
        <div className="mb-14 grid gap-x-20 gap-y-12 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Movers up={ranked.slice(0, 3)} down={ranked.slice(-3)} />
          {byVolume.length > 0 && <Turnover rows={byVolume.slice(0, 6)} />}
        </div>
      )}
      <Card>
        <div className="flex flex-wrap items-center gap-3 px-5 py-4 sm:px-6">
          <Segments label="Anlageklasse" value={kind} onChange={setKind} options={OPTIONS} />
          <Segments label="Sortierung" value={sort} onChange={setSort} options={[["name", "Übersicht"], ["change", "Veränderung"], ["volume", "Umsatz"]]} />
          <Input aria-label="Liste filtern" placeholder="Liste filtern" className="w-full sm:ml-auto sm:w-56" value={term} onChange={(e) => setTerm(e.target.value)} />
        </div>
        <Load query={markets} rows={10}>
          {() =>
            rows.length ? (
              <Table>
                <thead>
                  <tr>
                    <Th className="w-10" aria-label="Watchlist" />
                    <Th>Wert</Th>
                    <Th right>Kurs</Th>
                    <Th right>Veränderung</Th>
                    <Th right className="max-lg:hidden">Tagesspanne</Th>
                    <Th right className="max-md:hidden">Volumen</Th>
                    <Th className="max-sm:hidden">Handel</Th>
                    <Th>Daten</Th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => {
                    const { instrument: i, quote: q } = row;
                    return (
                      <tr key={i.symbol} className="hover:bg-raised/40">
                        <Td className="py-1.5">
                          <WatchButton symbol={i.symbol} watched={watched.has(i.symbol)} />
                        </Td>
                        <Td className="max-w-64 max-sm:max-w-32">
                          <SymbolLink symbol={i.symbol} name={i.name} assetClass={i.asset_class} />
                        </Td>
                        <Td right>{q ? <LivePrice instrument={i} quote={q} className="font-medium" /> : "–"}</Td>
                        <Td right>
                          <LiveDelta symbol={i.symbol} quote={q} />
                          {q && <span className="block text-2xs text-muted-foreground">{q.change_basis === "24h" ? "24 Stunden" : "zum Vortag"}</span>}
                        </Td>
                        <Td right className="text-muted-foreground max-lg:hidden">{q?.low != null && q.high != null ? `${price(q.low, undefined, i.asset_class)} – ${price(q.high, undefined, i.asset_class)}` : "–"}</Td>
                        <Td right className="text-muted-foreground max-md:hidden">{q?.volume ? compact(q.volume) : "–"}</Td>
                        <Td className="max-sm:hidden">
                          <Badge tone={row.market_open ? "up" : "neutral"}>{row.market_open ? "Geöffnet" : "Geschlossen"}</Badge>
                        </Td>
                        <Td>{q ? <LiveQuality symbol={i.symbol} quote={q} /> : <span className="text-xs text-warning">{row.error}</span>}</Td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            ) : (
              <Empty title="Keine Werte gefunden">Ändere den Filter oder suche oben nach weiteren {kind === "all" ? "Werten" : ASSET_LABEL[kind]}.</Empty>
            )
          }
        </Load>
      </Card>
    </>
  );
}
