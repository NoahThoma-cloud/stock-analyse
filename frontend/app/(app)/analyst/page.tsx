"use client";

import { BrainCircuit, LoaderCircle, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useEffect, useState } from "react";
import { DemoBadge, TimeAgo } from "@/components/market";
import { Report } from "@/components/report";
import { SymbolField } from "@/components/symbol-search";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Select, Textarea } from "@/components/ui/field";
import { Badge, Empty, ErrorNote, Load, Loading, PageHeader } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { AnalysisInfo, AnalysisInput, Instrument } from "@/lib/api-types";
import { useAnalysisProgress } from "@/lib/live";
import { useAction, useAnalyses, useAnalysis, useInstrument, usePortfolios, useStatus } from "@/lib/queries";
import { KIND_LABEL, type ReportKind } from "@/lib/report";
import { cn } from "@/lib/utils";

export default function AnalystPage() {
  return (
    <Suspense>
      <Analyst />
    </Suspense>
  );
}

function Analyst() {
  const params = useSearchParams();
  const router = useRouter();
  const analyses = useAnalyses();
  const status = useStatus();
  const requested = params.get("id");
  const symbol = params.get("symbol");
  const id = requested ?? (symbol ? null : analyses.data?.[0]?.id);
  const open = (next: string | null) => router.replace(next ? `/analyst?id=${next}` : "/analyst", { scroll: false });
  const ai = status.data?.ai_enabled ?? false;
  return (
    <>
      <PageHeader title="KI-Analyst" description={ai ? "Claude wertet Kurse, Indikatoren, Fundamentaldaten und Nachrichten aus und nennt Quellen und Datenlücken." : undefined} />
      {status.data && !ai && (
        <p className="mb-6 max-w-2xl text-base text-muted-foreground">
          Der KI-Analyst ist nicht eingerichtet. Einzelanalyse und Marktüberblick laufen nach festen Regeln.{" "}
          <Link href="/einstellungen" className="text-foreground underline underline-offset-4 hover:text-accent">
            Schlüssel hinterlegen
          </Link>
        </p>
      )}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="grid content-start grid-cols-1 gap-4">
          <NewAnalysis ai={ai} initialSymbol={symbol} onStarted={open} />
          <Card>
            <CardHeader title="Verlauf" />
            <Load query={analyses} rows={4}>
              {(rows) =>
                rows.length ? (
                  <ul className="scroll-thin max-h-[32rem] divide-y overflow-y-auto rounded-b-lg border-t">
                    {rows.map((row) => (
                      <li key={row.id}>
                        <button type="button" aria-current={row.id === id} onClick={() => open(row.id)} className={cn("w-full px-5 py-3.5 sm:px-6 text-left hover:bg-raised/60", row.id === id && "bg-raised")}>
                          <span className="block font-medium">{row.headline ?? (row.status === "running" ? "Wird erstellt …" : row.status === "failed" ? "Fehlgeschlagen" : KIND_LABEL[row.kind])}</span>
                          <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                            <span>
                              {[KIND_LABEL[row.kind], ...row.symbols].join(", ")}, <TimeAgo value={row.created_at} />
                            </span>
                            <DemoBadge show={row.is_demo} />
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <CardBody>
                    <p className="text-muted-foreground">Noch keine Berichte.</p>
                  </CardBody>
                )
              }
            </Load>
          </Card>
        </div>
        <Card>{id ? <Viewer key={id} id={id} onDeleted={() => open(null)} /> : <Empty icon={BrainCircuit} title="Wähle aus, was untersucht werden soll">Der Bericht erscheint hier, sobald er fertig ist.</Empty>}</Card>
      </div>
    </>
  );
}

function NewAnalysis({ ai, initialSymbol, onStarted }: { ai: boolean; initialSymbol: string | null; onStarted: (id: string) => void }) {
  const portfolios = usePortfolios();
  const preset = useInstrument(initialSymbol ?? "");
  const [kind, setKind] = useState<ReportKind>("asset");
  const [symbols, setSymbols] = useState<Instrument[]>([]);
  const [portfolioId, setPortfolioId] = useState("");
  const [question, setQuestion] = useState("");
  const loaded = preset.data?.instrument;
  useEffect(() => {
    if (loaded) {
      setKind("asset");
      setSymbols([loaded]);
    }
  }, [loaded]);
  const start = useAction((body: AnalysisInput) => api<AnalysisInfo>("/analyses", { body }), {
    quiet: true,
    refresh: [["analyses"]],
    onSuccess: (row) => onStarted(row.id),
  });
  const depot = portfolioId || portfolios.data?.[0]?.id || null;
  const ready = kind === "market" || (kind === "asset" && symbols.length >= 1) || (kind === "compare" && symbols.length >= 2) || (kind === "portfolio" && !!depot);
  const needsAi = !ai && (kind === "portfolio" || kind === "compare");
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    start.mutate({
      kind,
      symbols: kind === "asset" ? [symbols[0]!.symbol] : kind === "compare" ? symbols.map((s) => s.symbol) : [],
      question: question.trim() || null,
      portfolio_id: kind === "portfolio" ? depot : null,
      engine: "auto",
    });
  };
  return (
    <Card>
      <CardHeader title="Neue Analyse" />
      <CardBody>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <Field label="Art">
            {(id) => (
              <Select id={id} value={kind} onChange={(e) => setKind(e.target.value as ReportKind)}>
                {Object.entries(KIND_LABEL).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {kind === "asset" && <SymbolField value={symbols[0] ?? null} onChange={(i) => setSymbols(i ? [i] : [])} />}
          {kind === "compare" && (
            <div className="flex flex-col gap-2">
              {symbols.length < 5 && <SymbolField key={symbols.length} label="Werte hinzufügen (2 bis 5)" value={null} onChange={(i) => i && !symbols.some((s) => s.symbol === i.symbol) && setSymbols([...symbols, i])} />}
              <ul className="flex flex-wrap gap-1.5">
                {symbols.map((s) => (
                  <li key={s.symbol}>
                    <Badge className="text-foreground">
                      {s.name}
                      <button type="button" aria-label={`${s.name} entfernen`} onClick={() => setSymbols(symbols.filter((x) => x !== s))} className="rounded hover:text-down">
                        <X />
                      </button>
                    </Badge>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {kind === "portfolio" && (
            <Field label="Depot">
              {(id) => (
                <Select id={id} value={depot ?? ""} onChange={(e) => setPortfolioId(e.target.value)}>
                  {portfolios.data?.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          {ai && (
            <Field label="Frage oder Handelsidee (optional)">
              {(id) => <Textarea id={id} maxLength={600} placeholder="Lohnt sich ein Einstieg nach dem Rücksetzer?" value={question} onChange={(e) => setQuestion(e.target.value)} />}
            </Field>
          )}
          {needsAi && <p className="text-xs text-warning">Diese Analyse benötigt den KI-Analysten.</p>}
          {start.error && <ErrorNote error={start.error} />}
          <Button type="submit" variant="primary" disabled={!ready || needsAi} loading={start.isPending}>
            Analyse starten
          </Button>
        </form>
      </CardBody>
    </Card>
  );
}

function Viewer({ id, onDeleted }: { id: string; onDeleted: () => void }) {
  const analysis = useAnalysis(id);
  const progress = useAnalysisProgress(id);
  const remove = useAction(() => api(`/analyses/${id}`, { method: "DELETE" }), { refresh: [["analyses"]], success: "Bericht gelöscht", onSuccess: onDeleted });
  if (analysis.error && !analysis.data) return <div className="p-6"><ErrorNote error={analysis.error} retry={() => void analysis.refetch()} /></div>;
  if (!analysis.data) return <Loading rows={8} className="p-6" />;
  const data = analysis.data;
  if (data.status === "running") {
    return (
      <div className="flex flex-col items-start gap-3 px-5 py-10 sm:px-6" role="status">
        <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
        <p className="font-medium">{progress?.message ?? "Analyse läuft"}</p>
        <p className="text-sm text-muted-foreground">Du kannst weiterarbeiten. Wenn der Bericht fertig ist, bekommst du eine Benachrichtigung.</p>
      </div>
    );
  }
  return (
    <div className="px-5 py-5 lg:px-8 lg:py-7">
      {data.status === "failed" ? (
        <div className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold">Die Analyse ist fehlgeschlagen</h2>
          <ErrorNote error={new Error(data.error ?? "Unbekannter Fehler")} />
        </div>
      ) : (
        <Report analysis={data} />
      )}
      <Button variant="ghost" size="sm" className="mt-4 -ml-3" loading={remove.isPending} onClick={() => remove.mutate(undefined)}>
        <Trash2 /> Bericht löschen
      </Button>
    </div>
  );
}
