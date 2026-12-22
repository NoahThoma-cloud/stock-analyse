"use client";

import { ExternalLink, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { AnalysisOut } from "@/lib/api-types";
import { number, percent, price, when } from "@/lib/format";
import { useInstrument } from "@/lib/queries";
import type { AssetReport, CompareReport, MarketReport, PortfolioReport, Scenario, Stance } from "@/lib/report";
import { cn } from "@/lib/utils";
import { ToneScale } from "./charts/bars";
import { DemoNotice, QualityBadge, SymbolLink } from "./market";
import { OrderTicket, type TicketDraft } from "./order-ticket";
import { DirectionBadge } from "./signals";
import { Button } from "./ui/button";
import { Badge } from "./ui/misc";

const STANCE: Record<Stance, [string, "up" | "down" | "neutral"]> = { bullish: ["Bullisch", "up"], bearish: ["Bärisch", "down"], neutral: ["Neutral", "neutral"] };
const StanceBadge = ({ stance }: { stance: Stance }) => <Badge tone={STANCE[stance][1]}>{STANCE[stance][0]}</Badge>;

/** Absätze und einfache Aufzählungen; alles bleibt reiner Text. */
function Prose({ children }: { children: string }) {
  return (
    <div className="flex max-w-prose flex-col gap-2.5 leading-relaxed">
      {children
        .split(/\n{2,}/)
        .filter((block) => block.trim())
        .map((block, i) => {
          const lines = block.split("\n");
          return lines.every((l) => /^\s*[-•*]\s/.test(l)) ? (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {lines.map((l, j) => (
                <li key={j}>{l.replace(/^\s*[-•*]\s+/, "")}</li>
              ))}
            </ul>
          ) : (
            <p key={i} className="whitespace-pre-line">
              {block}
            </p>
          );
        })}
    </div>
  );
}

const Section = ({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) => (
  <section className="border-t py-5">
    <h3 className="mb-2.5 flex items-center gap-2.5 text-base font-semibold">
      {title} {aside}
    </h3>
    {children}
  </section>
);

const Bullets = ({ items }: { items: string[] }) => (
  <ul className="max-w-prose list-disc space-y-1.5 pl-5 leading-relaxed">
    {items.map((item) => (
      <li key={item}>{item}</li>
    ))}
  </ul>
);

function Scenarios({ cases, format }: { cases: [string, Scenario, "up" | "neutral" | "down"][]; format: (v: number | null) => string }) {
  return (
    <div className="divide-y border-y">
      {cases.map(([label, s, tone]) => (
        <article key={label} className="grid gap-x-8 gap-y-2 py-5 md:grid-cols-[11rem_minmax(0,1fr)]">
          <header className="flex items-baseline justify-between gap-2 md:flex-col md:justify-start md:gap-1">
            <h4 className={cn("font-semibold", tone === "up" && "text-up", tone === "down" && "text-down")}>{label}</h4>
            {s.probability_pct !== null && <span className="num text-xs text-muted-foreground">Gewicht {percent(s.probability_pct, { digits: 0 })}</span>}
          </header>
          <div>
            <p className="leading-relaxed">{s.thesis}</p>
          <dl className="grid gap-1 pt-3 text-xs">
            <div>
              <dt className="inline text-muted-foreground">Auslöser: </dt>
              <dd className="inline">{s.trigger}</dd>
            </div>
            {s.target_price !== null && (
              <div>
                <dt className="inline text-muted-foreground">Kurszone: </dt>
                <dd className="num inline font-medium">{format(s.target_price)}</dd>
              </div>
            )}
          </dl>
          </div>
        </article>
      ))}
    </div>
  );
}

const Fact = ({ label, value }: { label: string; value: string }) => (
  <div>
    <dt className="text-xs text-muted-foreground">{label}</dt>
    <dd className="num mt-0.5 font-medium">{value}</dd>
  </div>
);

function AssetBody({ report: r, symbol }: { report: AssetReport; symbol: string }) {
  const info = useInstrument(symbol);
  const [ticket, setTicket] = useState<TicketDraft | null>(null);
  const instrument = info.data?.instrument;
  const p = (v: number | null) => price(v, instrument?.currency, instrument?.asset_class);
  const s = r.setup;
  return (
    <>
      <Section title="Marktstatus">
        <Prose>{r.market_status}</Prose>
      </Section>
      <Section title="Technische Analyse">
        <Prose>{r.technical_analysis}</Prose>
      </Section>
      <Section title="Fundamentalanalyse">
        <Prose>{r.fundamental_analysis}</Prose>
      </Section>
      <Section title="Nachrichten">
        <Prose>{r.news_summary}</Prose>
      </Section>
      <Section title="Makro-Umfeld">
        <Prose>{r.macro_context}</Prose>
      </Section>
      <Section title="Szenarien">
        <Scenarios format={p} cases={[["Bull Case", r.bull_case, "up"], ["Base Case", r.base_case, "neutral"], ["Bear Case", r.bear_case, "down"]]} />
        {r.bull_case.probability_pct !== null && <p className="mt-2 text-xs text-muted-foreground">Gewichte sind subjektive Einschätzungen, keine berechneten Wahrscheinlichkeiten.</p>}
      </Section>
      <Section title="Handels-Setup" aside={s.direction !== "none" && <DirectionBadge direction={s.direction} />}>
        <Prose>{s.rationale}</Prose>
        {s.direction !== "none" && (
          <>
            <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Fact label="Einstiegszone" value={`${price(s.entry_low, undefined, instrument?.asset_class)} – ${p(s.entry_high)}`} />
              <Fact label="Stop-Loss" value={p(s.stop_loss)} />
              <Fact label="Take-Profit" value={p(s.take_profit)} />
              <Fact label="Chance/Risiko" value={s.risk_reward ? `${number(s.risk_reward, 1)} : 1` : "–"} />
            </dl>
            {s.direction === "long" && instrument && (
              <Button size="sm" className="mt-4" onClick={() => setTicket({ instrument, stop: s.stop_loss, target: s.take_profit })}>
                Paper-Order vorbereiten
              </Button>
            )}
          </>
        )}
      </Section>
      <Section title="Wann die Einschätzung hinfällig ist">
        <Prose>{r.invalidation}</Prose>
      </Section>
      {r.key_risks.length > 0 && (
        <Section title="Wichtigste Risiken">
          <Bullets items={r.key_risks} />
        </Section>
      )}
      <OrderTicket open={!!ticket} onOpenChange={(o) => !o && setTicket(null)} draft={ticket ?? {}} />
    </>
  );
}

function PortfolioBody({ report: r }: { report: PortfolioReport }) {
  return (
    <>
      <Section title="Aufteilung">
        <Prose>{r.allocation}</Prose>
      </Section>
      <Section title="Risikobewertung">
        <Prose>{r.risk_assessment}</Prose>
      </Section>
      <Section title="Währungsrisiko">
        <Prose>{r.currency_risk}</Prose>
      </Section>
      <div className="grid gap-x-8 md:grid-cols-2">
        <Section title="Stärken">
          <Bullets items={r.strengths} />
        </Section>
        <Section title="Schwächen">
          <Bullets items={r.weaknesses} />
        </Section>
      </div>
      <Section title="Ideen">
        <ul className="grid gap-4">
          {r.ideas.map((idea) => (
            <li key={idea.title} className="max-w-prose">
              <p className="flex items-center gap-2 font-medium">
                {idea.title} <Badge tone={idea.priority === "hoch" ? "warning" : "neutral"}>Priorität {idea.priority}</Badge>
              </p>
              <p className="mt-1 leading-relaxed text-muted-foreground">{idea.detail}</p>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Verhalten in Szenarien">
        <Prose>{r.scenarios}</Prose>
      </Section>
    </>
  );
}

function MarketBody({ report: r }: { report: MarketReport }) {
  return (
    <>
      {r.sections.map((s) => (
        <Section key={s.title} title={s.title} aside={<StanceBadge stance={s.stance} />}>
          <Prose>{s.text}</Prose>
        </Section>
      ))}
      <Section title="Szenarien">
        <dl className="grid max-w-prose gap-3 leading-relaxed">
          {([["Bull Case", r.bull_case, "text-up"], ["Base Case", r.base_case, ""], ["Bear Case", r.bear_case, "text-down"]] as const).map(([label, text, tone]) => (
            <div key={label}>
              <dt className={cn("font-medium", tone)}>{label}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
      </Section>
      {r.watch_next.length > 0 && (
        <Section title="Worauf es als Nächstes ankommt">
          <Bullets items={r.watch_next} />
        </Section>
      )}
    </>
  );
}

function CompareBody({ report: r }: { report: CompareReport }) {
  return (
    <>
      <div className="grid gap-px overflow-hidden rounded-md border bg-border md:grid-cols-2">
        {[...r.assets]
          .sort((a, b) => b.score - a.score)
          .map((a) => (
            <article key={a.symbol} className="bg-background p-4">
              <header className="mb-3 flex items-center justify-between gap-3">
                <SymbolLink symbol={a.symbol} name={a.symbol} />
                <span className="flex items-center gap-2">
                  <StanceBadge stance={a.stance} />
                  <span className="num font-semibold">{a.score}/100</span>
                </span>
              </header>
              <h4 className="mb-1 text-xs text-muted-foreground">Stärken</h4>
              <Bullets items={a.strengths} />
              <h4 className="mt-3 mb-1 text-xs text-muted-foreground">Schwächen</h4>
              <Bullets items={a.weaknesses} />
              <p className="mt-3 border-t pt-3 leading-relaxed">{a.fit}</p>
            </article>
          ))}
      </div>
      <Section title="Fazit">
        <Prose>{r.conclusion}</Prose>
      </Section>
      <Section title="Wichtigste Risiken">
        <Bullets items={r.key_risks} />
      </Section>
    </>
  );
}

export function Report({ analysis }: { analysis: AnalysisOut }) {
  const report = analysis.report as unknown as AssetReport & PortfolioReport & MarketReport & CompareReport;
  return (
    <article>
      <header className="pb-5">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <Badge tone={analysis.engine === "claude" ? "up" : "neutral"}>{analysis.engine === "claude" ? "Claude" : "Regelbasiert, ohne KI"}</Badge>
          {report.stance && <StanceBadge stance={report.stance} />}
          <span className="text-xs text-muted-foreground">{when(analysis.finished_at ?? analysis.created_at)}</span>
        </div>
        <h2 className="max-w-3xl text-2xl font-semibold tracking-tight text-balance">{report.headline}</h2>
        {analysis.question && <p className="mt-2 max-w-prose text-muted-foreground">Deine Frage: {analysis.question}</p>}
      </header>
      {analysis.is_demo && (
        <div className="mb-5 rounded-md border border-dashed border-info/60 px-5 py-4">
          <DemoNotice>Dieser Bericht beruht auf Demo-Daten. Alle Kurse sind künstlich, eine reale Handelsentscheidung lässt sich daraus nicht ableiten.</DemoNotice>
        </div>
      )}
      {!!report.system_notes?.length && (
        <ul className="mb-5 flex flex-col gap-1.5 text-sm text-warning">
          {report.system_notes.filter((n) => !(analysis.is_demo && n.includes("Demo"))).map((note) => (
            <li key={note} className="flex items-start gap-2">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {note}
            </li>
          ))}
        </ul>
      )}
      <section className="pb-5">
        <h3 className="mb-2.5 text-base font-semibold">Zusammenfassung</h3>
        <Prose>{report.executive_summary}</Prose>
      </section>
      {analysis.kind === "asset" && <AssetBody report={report} symbol={analysis.symbols[0]!} />}
      {analysis.kind === "portfolio" && <PortfolioBody report={report} />}
      {analysis.kind === "market" && <MarketBody report={report} />}
      {analysis.kind === "compare" && <CompareBody report={report} />}
      <Section title="Konfidenz">
        {report.confidence === null ? (
          <p className="max-w-prose text-muted-foreground">{analysis.is_demo ? "Für Demo-Daten wird kein Wert ausgewiesen." : report.confidence_reason}</p>
        ) : (
          <div className="max-w-sm">
            <p className="num mb-2 text-lg font-semibold">{report.confidence}/100</p>
            <ToneScale value={report.confidence} label="Konfidenz" />
            <p className="mt-3 text-sm text-muted-foreground">{report.confidence_reason} Der Wert beschreibt die Qualität der Datenlage, nicht die Gewinnchance.</p>
          </div>
        )}
      </Section>
      {report.missing_data.length > 0 && (
        <Section title="Fehlende Daten">
          <Bullets items={report.missing_data} />
        </Section>
      )}
      <Section title="Quellen und Datenstand">
        <ul className="grid gap-2 text-sm">
          {analysis.sources?.map((source) => (
            <li key={`${source.kind}${source.label}${source.url}`} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              {source.url ? (
                <a href={source.url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1.5 underline decoration-line underline-offset-4 hover:text-accent">
                  {source.label} <ExternalLink className="size-3.5" aria-hidden />
                </a>
              ) : (
                <span>
                  {source.kind} <span className="text-muted-foreground">({source.label})</span>
                </span>
              )}
              {source.quality && <QualityBadge data={{ quality: source.quality, source: source.label, as_of: source.as_of }} short />}
              {source.as_of && <span className="num text-xs text-muted-foreground">Stand {when(source.as_of)}</span>}
            </li>
          ))}
        </ul>
        <p className="mt-5 max-w-prose text-xs leading-relaxed text-muted-foreground">
          Keine Anlageberatung. Der Bericht beschreibt mögliche Szenarien, keine sicheren Prognosen.
          {analysis.model && ` Modell: ${analysis.model}.`}
          {analysis.usage?.output_tokens ? ` Verbrauch: ${number(analysis.usage.input_tokens, 0)} Eingabe- und ${number(analysis.usage.output_tokens, 0)} Ausgabe-Tokens.` : ""}
        </p>
      </Section>
    </article>
  );
}
