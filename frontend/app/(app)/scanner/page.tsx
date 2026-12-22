"use client";

import { Radar } from "lucide-react";
import { useState } from "react";
import { DemoNotice, TimeAgo } from "@/components/market";
import { SignalList } from "@/components/signals";
import { SearchDialog } from "@/components/symbol-search";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/field";
import { Empty, Load, PageHeader, Segments } from "@/components/ui/misc";
import { api, sym } from "@/lib/api";
import type { ScanResult } from "@/lib/api-types";
import { TF_LONG } from "@/lib/format";
import { useAction, useSignals, useStatus } from "@/lib/queries";

export default function Scanner() {
  const [scope, setScope] = useState<"all" | "watchlist">("all");
  const [direction, setDirection] = useState<"" | "long" | "short" | "neutral">("");
  const [timeframe, setTimeframe] = useState("");
  const [minimum, setMinimum] = useState("0");
  const [sort, setSort] = useState<"quality" | "time">("quality");
  const [search, setSearch] = useState(false);
  const signals = useSignals({ scope, direction, timeframe, min_quality: Number(minimum), limit: 200 });
  const status = useStatus();
  const scan = useAction((symbol: string) => api<ScanResult>(`/signals/scan/${sym(symbol)}`, { method: "POST" }), {
    refresh: [["signals"]],
    success: (r) => (r.signals.length ? `${r.signals.length} Signal${r.signals.length > 1 ? "e" : ""} gefunden` : "Kein neues Signal auf den letzten Kerzen"),
  });
  const last = status.data?.scanner;
  const rows = [...(signals.data ?? [])].sort((a, b) => (sort === "quality" ? b.quality - a.quality || b.bar_time - a.bar_time : b.bar_time - a.bar_time || b.quality - a.quality));
  return (
    <>
      <PageHeader title="Scanner" description="Sucht auf abgeschlossenen Kerzen nach Trendwechseln, Ausbrüchen, Volumenspitzen und Extremwerten. Signale sind Hinweise für deine eigene Prüfung, keine sicheren Gewinne.">
        <Button loading={scan.isPending} onClick={() => setSearch(true)}>
          <Radar /> Wert jetzt scannen
        </Button>
      </PageHeader>
      <Card>
        <div className="flex flex-wrap items-center gap-3 px-5 py-4 sm:px-6">
          <Segments label="Umfang" value={scope} onChange={setScope} options={[["all", "Alle Märkte"], ["watchlist", "Watchlist"]]} />
          <Segments label="Richtung" value={direction} onChange={setDirection} options={[["", "Alle"], ["long", "Long"], ["short", "Short"], ["neutral", "Neutral"]]} />
          <Select aria-label="Zeiteinheit" className="w-auto" value={timeframe} onChange={(e) => setTimeframe(e.target.value)}>
            <option value="">Alle Zeiteinheiten</option>
            {["1h", "4h", "1d"].map((tf) => (
              <option key={tf} value={tf}>
                {TF_LONG[tf]}
              </option>
            ))}
          </Select>
          <Select aria-label="Mindestqualität" className="w-auto" value={minimum} onChange={(e) => setMinimum(e.target.value)}>
            <option value="0">Jede Qualität</option>
            {[40, 55, 70].map((q) => (
              <option key={q} value={q}>
                Qualität ab {q}
              </option>
            ))}
          </Select>
          <Select aria-label="Sortierung" className="w-auto" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
            <option value="quality">Beste zuerst</option>
            <option value="time">Neueste zuerst</option>
          </Select>
          {last && (
            <p className="text-xs text-muted-foreground sm:ml-auto">
              Letzter Lauf <TimeAgo value={last.at} />, {last.symbols} Werte
              {last.errors.length > 0 && <span className="text-warning" title={last.errors.join("\n")}>, {last.errors.length} ohne Daten</span>}
            </p>
          )}
        </div>
        {rows.some((r) => r.is_demo) && (
          <div className="border-t px-5 py-3 sm:px-6">
            <DemoNotice>Signale mit der Kennzeichnung „Demo“ beruhen auf künstlichen Kursen und sagen nichts über reale Märkte aus.</DemoNotice>
          </div>
        )}
        <div className="border-t">
          <Load query={signals} rows={8}>
            {() =>
              rows.length ? (
                <SignalList signals={rows} />
              ) : (
                <Empty icon={Radar} title="Keine passenden Signale">
                  {status.data && !status.data.worker_alive ? "Der Hintergrunddienst läuft nicht, daher wird gerade nicht gescannt." : "Lockere die Filter oder warte auf den nächsten Lauf."}
                </Empty>
              )
            }
          </Load>
        </div>
      </Card>
      <SearchDialog
        open={search}
        onOpenChange={setSearch}
        onPick={(item) => {
          setSearch(false);
          scan.mutate(item.symbol);
        }}
      />
    </>
  );
}
