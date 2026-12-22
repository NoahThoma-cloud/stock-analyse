"use client";

import { Newspaper, Radar, Star } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useEffect, useState } from "react";
import { ToneScale } from "@/components/charts/bars";
import { DotField } from "@/components/dots/dot-field";
import { DotNumber } from "@/components/dots/dot-number";
import { EquityChart } from "@/components/equity";
import { Delta, DemoBadge, LiveDelta, LivePrice, LiveQuality, Sparkline, SymbolLink, TimeAgo } from "@/components/market";
import { NewsStory, newsKey, Origin } from "@/components/news";
import { SignalTickets } from "@/components/signal-tickets";
import { StopSection } from "@/components/stop-choice";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/field";
import { Empty, ErrorNote, Load, Skeleton, Table, Td, Th } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { AnalysisInfo, PortfolioHistory, PortfolioInfo, PortfolioView, RiskSettingsBody } from "@/lib/api-types";
import { DepotCurrency, useCurrency, useMoney } from "@/lib/currency";
import { number, percent, when } from "@/lib/format";
import { isImportant, newsHeadline, stories } from "@/lib/news";
import { useAction, useAnalyses, useChart, useHistory, useMyNews, useNews, usePortfolio, usePortfolios, useRiskSettings, useSentiment, useSignals, useStatus, useWatchlist } from "@/lib/queries";
import { biggest, dotName, dotValue, headline, heroDots, level, limitHeadline, limitsInMoney, topSignals } from "@/lib/story";
import { cn } from "@/lib/utils";

const DAY_BASIS = { snapshot: "seit Tagesbeginn", created: "seit Eröffnung heute", quotes: "aus Kursänderungen" } as const;
const STORAGE = "atlas:dashboard-portfolio";

export default function Dashboard() {
  const portfolios = usePortfolios();
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => setChosen(localStorage.getItem(STORAGE)), []);
  const active = portfolios.data?.find((p) => p.id === chosen) ?? portfolios.data?.[0];
  const portfolio = usePortfolio(active?.id);
  const history = useHistory(active?.id);
  const settings = useRiskSettings();
  const p = portfolio.data;
  const pick = (id: string) => {
    setChosen(id);
    localStorage.setItem(STORAGE, id);
  };
  const error = portfolios.error ?? portfolio.error;

  return (
    <DepotCurrency value={p?.base_currency ?? "EUR"}>
      <div className="flex flex-col gap-28 lg:gap-40">
        {p ? (
          <Hero portfolio={p} all={portfolios.data ?? []} onPick={pick} />
        ) : (
          <div className="page pt-10 lg:pt-16">
            {error ? (
              <ErrorNote error={error} retry={() => void (portfolios.error ? portfolios : portfolio).refetch()} />
            ) : (
              <div role="status" aria-label="Wird geladen" className="h-[34rem] max-w-xl space-y-4">
                <Skeleton className="h-12" />
                <Skeleton className="h-12 w-3/4" />
              </div>
            )}
          </div>
        )}
        {!!p?.positions.length && <StopSection portfolio={p} />}
        <MyNews />
        <Signals skip={biggest(p?.positions ?? [])?.symbol} />
        {p && p.equity > 0 && settings.data && <Limits portfolio={p} settings={settings.data} />}
        {p && <Depot portfolio={p} history={history} />}
        <Watchlist />
        <Market />
      </div>
    </DepotCurrency>
  );
}

const More = ({ href, children }: { href: string; children: string }) => (
  <Link href={href} className="py-2 text-base font-medium whitespace-nowrap hover:text-accent">
    {children}
  </Link>
);

const Heading = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
    <h2 className="title-2 max-w-2xl">{title}</h2>
    {children}
  </div>
);

function Hero({ portfolio: p, all, onPick }: { portfolio: PortfolioView; all: PortfolioInfo[]; onPick: (id: string) => void }) {
  const money = useMoney();
  const currency = useCurrency();
  const top = biggest(p.positions);
  const frame = top && ["crypto", "forex"].includes(top.asset_class) ? "4h" : "1d";
  const chart = useChart(top?.symbol ?? "", frame);
  const dots = heroDots(p);
  const series = chart.data?.series;
  const closes = series?.close.slice(-40);
  const since = series?.time.at(-40) ?? series?.time[0];
  const amount = (count: number, exact: number) => (dots.value === 1 ? number(count, 0) : money(exact, { digits: 0 }));
  const rest = p.positions.length - 1;
  const others = p.positions.reduce((sum, x) => sum + (x === top ? 0 : x.value), 0);
  const parts = [
    p.cash > 0 && `${amount(dots.cash, p.cash)} liegen als Bargeld bereit`,
    top && `${amount(dots.kept + dots.trail, top.value)} stecken in ${top.name}${since && dots.trail ? ` und folgen dem Kurs seit dem ${new Intl.DateTimeFormat("de-DE", { day: "numeric", month: "long" }).format(since * 1000)}` : ""}`,
    rest > 0 && `${amount(dots.others, others)} in ${rest === 1 ? "einer weiteren Position" : `${rest} weiteren Positionen`}`,
  ].filter(Boolean) as string[];
  const story = parts.length > 1 ? `${parts.slice(0, -1).join(", ")}${rest > 0 ? " und " : ", "}${parts.at(-1)}.` : parts.length ? `${parts[0]}.` : "";
  return (
    <section className="pt-8 lg:pt-16">
      <div className="page relative z-10">
        <h1 className="title-1 max-w-[40rem]">{headline(p)}</h1>
      </div>
      {p.equity > 0 && (
        <DotNumber
          dots={dots}
          closes={closes}
          waiting={chart.isLoading}
          last={top?.price}
          label={top && top.price !== null ? `${top.name} ${level(top.price >= 1000 ? Math.round(top.price) : top.price, top.currency, top.asset_class)}` : undefined}
          description={`Gesamtwert ${money(p.equity)}, dargestellt aus Punkten. ${story}`}
          className="mx-auto mt-6 max-w-[1440px] lg:-mt-[min(8.9vw,8rem)]"
        />
      )}
      <div className="page mt-4 flex flex-wrap items-start justify-between gap-x-12 gap-y-4 lg:mt-3">
        {p.equity > 0 ? (
          <p className="max-w-xl text-base">
            <strong className="font-semibold">{dots.value === 1 ? `Jeder Punkt ist ${dotName(1, currency)}.` : `Jeder Punkt steht für ${dotName(dots.value, currency)}.`}</strong> <span className="text-muted-foreground">{story}</span>
          </p>
        ) : (
          <div>
            <p className="max-w-xl text-base text-muted-foreground">Zahle Kapital ein oder erfasse deine erste Position, dann erscheint hier dein Depot.</p>
            <Button asChild variant="primary" size="lg" className="mt-6">
              <Link href="/portfolio">Zum Portfolio</Link>
            </Button>
          </div>
        )}
        <div className="flex flex-col items-start gap-3 text-base lg:items-end">
          <p className="flex flex-wrap items-center gap-x-2 text-muted-foreground">
            {p.day_pnl === null ? (
              "Tagesveränderung noch nicht verfügbar"
            ) : (
              <>
                <Delta amount={p.day_pnl} value={p.day_pnl_pct} /> {p.day_basis && DAY_BASIS[p.day_basis]}
              </>
            )}
            <DemoBadge show={p.is_demo} />
          </p>
          {all.length > 1 && (
            <Select aria-label="Depot" className="w-auto" value={p.id} onChange={(e) => onPick(e.target.value)}>
              {all.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </Select>
          )}
        </div>
      </div>
    </section>
  );
}

/** Die wichtigsten Meldungen zu den eigenen Werten; ohne eigene Werte bleibt der Abschnitt weg. */
function MyNews() {
  const news = useMyNews();
  if (!news.data?.items.length) return null;
  const all = stories(news.data.items);
  const important = all.filter((s) => isImportant(s.lead));
  const next = news.data.reports[0];
  return (
    <section className="page">
      <Heading title={newsHeadline(important, news.data.names)}>
        <More href="/nachrichten">Alle Nachrichten</More>
      </Heading>
      <ul className="mt-8 lg:mt-10">
        {(important.length ? important : all).slice(0, 3).map((s) => (
          <NewsStory key={newsKey(s.lead)} story={{ ...s, more: [] }} names={news.data.names} large />
        ))}
      </ul>
      {next && (
        <p className="border-t pt-5 text-base text-muted-foreground">
          Nächste Quartalszahlen: <span className="text-foreground">{next.name}</span>, {next.estimated && "voraussichtlich um "}
          {when(next.next_report, "day")}
        </p>
      )}
    </section>
  );
}

function Signals({ skip }: { skip?: string }) {
  const signals = useSignals({ min_quality: 50, limit: 40 });
  return (
    <section>
      <div className="page">
        <Heading title={skip ? "Weitere Signale" : "Aktuelle Signale"}>
          <More href="/scanner">Alle ansehen</More>
        </Heading>
      </div>
      <div className="mt-8 lg:mt-10">
        <Load query={signals} rows={3}>
          {(rows) => {
            const top = topSignals(rows, skip);
            return top.length ? (
              <SignalTickets signals={top} />
            ) : (
              <div className="page">
                <Card>
                  <Empty icon={Radar} title="Gerade keine starken Signale">
                    Der Scanner prüft die Märkte laufend und zeigt hier alles ab Qualität 50. Schwächere Signale findest du im Scanner.
                  </Empty>
                </Card>
              </div>
            );
          }}
        </Load>
      </div>
    </section>
  );
}

const FILLS = { crypto: "var(--color-ember)", risk: "#ffffff", day: "#ffffff" } as const;

function Limits({ portfolio: p, settings }: { portfolio: PortfolioView; settings: RiskSettingsBody }) {
  const money = useMoney();
  const currency = useCurrency();
  const limits = limitsInMoney(p, settings);
  // Alle Felder teilen sich einen Maßstab, sonst wären ihre Größen nicht vergleichbar.
  const value = dotValue(Math.max(...limits.flatMap((l) => [l.limit, l.used])), 1300);
  const top = biggest(p.positions);
  const unprotected = p.positions.filter((x) => x.stop_loss === null).length;
  const columns = (count: number) => Math.max(8, Math.min(54, Math.ceil(Math.sqrt(count * (count > 500 ? 2.9 : 1.5)))));
  return (
    <section className="page">
      <Heading title={limitHeadline(limits, currency)}>
        <More href="/risiko">Rechner öffnen</More>
      </Heading>
      <p className="mt-5 max-w-lg text-base text-muted-foreground">
        Jedes Feld ist eine deiner Grenzen, jeder Punkt {value === 1 ? dotName(1, currency) : `steht für ${dotName(value, currency)}`}. Paper-Orders, die nicht mehr hineinpassen, lehnt Atlas ab.
      </p>
      <div className="mt-10 flex flex-wrap items-end gap-x-14 gap-y-10 lg:mt-12">
        {limits.map((l) => {
          const total = Math.round(l.limit / value);
          const used = l.used > 0 ? Math.max(1, Math.round(l.used / value)) : 0;
          const over = l.used > l.limit + 0.005;
          return (
            <div key={l.key} className="min-w-0">
              <DotField total={total} used={used} columns={columns(Math.max(total, used))} fill={over ? "var(--color-destructive)" : FILLS[l.key]} />
              <p className="mt-4 text-base font-semibold">{l.label}</p>
              <p className={cn("num text-sm", over ? "text-destructive" : "text-muted-foreground")}>
                {money(l.used)} von {money(l.limit)}
                {over && ", überschritten"}
              </p>
            </div>
          );
        })}
      </div>
      {top && (
        <p className={cn("mt-10 max-w-xl text-base", top.weight_pct > settings.max_position_pct ? "text-destructive" : "text-muted-foreground")}>
          Größte Position ist {top.name} mit {percent(top.weight_pct, { digits: 1 })} des Depots, erlaubt sind {percent(settings.max_position_pct, { digits: 0 })}.
        </p>
      )}
      {unprotected > 0 && (
        <p className="mt-2 max-w-xl text-base text-warning">
          {unprotected === 1 ? "Eine Position hat keinen Stop-Loss und zählt" : `${unprotected} Positionen haben keinen Stop-Loss und zählen`} mit vollem Wert zum Risiko.
        </p>
      )}
    </section>
  );
}

function Depot({ portfolio: p, history }: { portfolio: PortfolioView; history: ReturnType<typeof useHistory> }) {
  const money = useMoney();
  const rows = [...p.positions].sort((a, b) => b.value - a.value);
  const gain = p.total_pnl;
  return (
    <section className="page">
      <Heading title={Math.abs(gain) < 0.005 ? "Dein Depot steht auf null" : `Seit dem Start ${gain > 0 ? "im Plus" : "im Minus"}: ${money(gain, { signed: true })}`}>
        <More href="/portfolio">Portfolio öffnen</More>
      </Heading>
      <div className="mt-8 grid gap-x-14 gap-y-8 lg:grid-cols-[minmax(0,1fr)_15rem]">
        <Load query={history} rows={5}>
          {(data: PortfolioHistory) => <EquityChart history={data} className="h-64" />}
        </Load>
        <Figures portfolio={p} drawdown={history.data?.drawdown?.current_drawdown_pct} />
      </div>
      {rows.length > 0 && (
        <Card className="mt-10 pt-2">
          <Table>
            <thead>
              <tr>
                <Th>{rows.length > 5 ? `5 größte von ${rows.length} Positionen` : "Position"}</Th>
                <Th right>Bestand</Th>
                <Th right className="max-sm:hidden">Anteil</Th>
                <Th right>Gewinn / Verlust</Th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, 5).map((x) => (
                <tr key={x.id}>
                  <Td className="max-w-52 max-sm:max-w-32">
                    <SymbolLink symbol={x.symbol} name={x.name} assetClass={x.asset_class} />
                  </Td>
                  <Td right className="font-medium">{money(x.value)}</Td>
                  <Td right className="max-sm:hidden">{percent(x.weight_pct, { digits: 1 })}</Td>
                  <Td right>
                    <span className="flex flex-col items-end sm:flex-row sm:justify-end sm:gap-2">
                      <Delta amount={x.pnl} />
                      <span className="text-muted-foreground">{percent(x.pnl_pct, { signed: true })}</span>
                    </span>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
    </section>
  );
}

function Figures({ portfolio: p, drawdown }: { portfolio: PortfolioView; drawdown?: number }) {
  const money = useMoney();
  const items: [string, ReactNode][] = [
    ["Rendite", p.total_return_pct === null ? "–" : <Delta key="v" value={p.total_return_pct} />],
    ["Verfügbares Kapital", money(p.cash)],
    ["Investiert", percent(p.exposure_pct, { digits: 1 })],
    ["Unter Höchststand", percent(drawdown === undefined ? null : -Math.abs(drawdown), { digits: 1 })],
  ];
  return (
    <dl className="grid content-start gap-x-6 max-lg:grid-cols-2">
      {items.map(([label, value]) => (
        <div key={label} className="border-t py-3 first:border-t-0 max-lg:[&:nth-child(2)]:border-t-0 lg:first:pt-0">
          <dt className="text-sm text-muted-foreground">{label}</dt>
          <dd className="num text-base font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Watchlist() {
  const list = useWatchlist();
  return (
    <section className="page">
      <Heading title="Watchlist">
        <More href="/maerkte">Märkte ansehen</More>
      </Heading>
      <Card className="mt-8 pt-2">
        <Load query={list} rows={7}>
          {(rows) =>
            rows.length ? (
              <Table>
                <thead>
                  <tr>
                    <Th>Wert</Th>
                    <Th className="max-sm:hidden">30 Tage</Th>
                    <Th right>Kurs</Th>
                    <Th right>Tag</Th>
                    <Th className="max-md:hidden">Daten</Th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.instrument.symbol}>
                      <Td className="max-w-52 max-sm:max-w-32">
                        <SymbolLink symbol={row.instrument.symbol} name={row.instrument.name} assetClass={row.instrument.asset_class} />
                      </Td>
                      <Td className="max-sm:hidden">
                        <Sparkline values={row.spark} width={132} />
                      </Td>
                      <Td right>{row.quote ? <LivePrice instrument={row.instrument} quote={row.quote} className="font-medium" /> : <span title={row.error ?? undefined}>–</span>}</Td>
                      <Td right>
                        <LiveDelta symbol={row.instrument.symbol} quote={row.quote} />
                      </Td>
                      <Td className="max-md:hidden">{row.quote ? <LiveQuality symbol={row.instrument.symbol} quote={row.quote} short /> : <span className="text-xs text-warning">{row.error}</span>}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <Empty icon={Star} title="Deine Watchlist ist leer">
                Markiere Werte in der Marktübersicht mit dem Stern, dann stehen sie hier.
                <Button asChild>
                  <Link href="/maerkte">Zu den Märkten</Link>
                </Button>
              </Empty>
            )
          }
        </Load>
      </Card>
    </section>
  );
}

function Market() {
  return (
    <section className="page grid gap-x-20 gap-y-20 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <div>
        <Brief />
        <Sentiment />
      </div>
      <News />
    </section>
  );
}

function Brief() {
  const analyses = useAnalyses();
  const status = useStatus();
  const latest = analyses.data?.find((a) => a.kind === "market" && a.status !== "failed");
  const start = useAction(() => api<AnalysisInfo>("/analyses", { body: { kind: "market" } }), { refresh: [["analyses"]], success: "Marktüberblick wird erstellt" });
  const ai = status.data?.ai_enabled;
  return (
    <Load query={analyses} rows={2}>
      {() => (
        <>
          <h2 className="title-2">{latest ? (latest.headline ?? "Der Marktüberblick wird erstellt") : "Was den Markt gerade bewegt"}</h2>
          <div className="mt-5 flex max-w-lg flex-wrap items-center gap-2 text-base text-muted-foreground">
            {latest ? (
              <>
                {ai ? "KI-Marktüberblick" : "Regelbasierter Marktüberblick, die KI ist nicht eingerichtet"}, <TimeAgo value={latest.created_at} />
                <DemoBadge show={latest.is_demo} />
              </>
            ) : ai ? (
              "Claude fasst Marktbreite, Trends, Nachrichten und Makrolage zusammen."
            ) : (
              "Atlas fasst Marktbreite, Trend und Momentum nach festen Regeln zusammen. Mit einem Anthropic-Schlüssel übernimmt Claude die Einordnung."
            )}
          </div>
          <div className="mt-6 flex flex-wrap gap-3">
            {latest && (
              <Button asChild variant="primary">
                <Link href={`/analyst?id=${latest.id}`}>Bericht lesen</Link>
              </Button>
            )}
            <Button variant={latest ? "secondary" : "primary"} loading={start.isPending || latest?.status === "running"} onClick={() => start.mutate(undefined)}>
              {latest ? "Neu erstellen" : "Überblick erstellen"}
            </Button>
          </div>
        </>
      )}
    </Load>
  );
}

function Sentiment() {
  const sentiment = useSentiment();
  return (
    <div className="mt-14">
      <h3 className="text-lg font-semibold tracking-tight">Marktstimmung</h3>
      <p className="mt-1 text-muted-foreground">Aus Tageskerzen berechnet. 0 steht für schwach, 100 für stark.</p>
      <div className="mt-5">
        <Load query={sentiment} rows={3}>
          {(groups) => (
            <ul>
              {groups.map((group) => (
                <li key={group.group} className="border-t py-4">
                  <div className="flex items-center justify-between gap-3">
                    <span className="flex items-center gap-2 font-medium">
                      {group.group} <DemoBadge show={group.is_demo} />
                    </span>
                    <span>
                      {group.label} {group.score !== null && <span className="num text-muted-foreground">{group.score}</span>}
                    </span>
                  </div>
                  {group.score !== null && (
                    <>
                      <div className="mt-4 mb-3">
                        <ToneScale value={group.score} label={`Stimmung ${group.group}`} />
                      </div>
                      <p className="text-xs text-muted-foreground">{group.parts.map((part) => part.detail).join(". ")}</p>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Load>
      </div>
    </div>
  );
}

function News() {
  const news = useNews();
  return (
    <div>
      <h2 className="text-lg font-semibold tracking-tight">Notenbanken und Gesamtmarkt</h2>
      <div className="mt-4">
        <Load query={news} rows={4}>
          {(items) =>
            items.length ? (
              <ul>
                {items.slice(0, 6).map((item) => (
                  <li key={newsKey(item)} className="border-t py-4">
                    {item.url ? (
                      <a href={item.url} target="_blank" rel="noreferrer noopener" className="text-base font-medium hover:text-accent">
                        {item.title}
                      </a>
                    ) : (
                      <span className="text-base font-medium">{item.title}</span>
                    )}
                    <Origin item={item} className="mt-1.5" />
                  </li>
                ))}
              </ul>
            ) : (
              <Empty icon={Newspaper} title="Keine Nachrichten verfügbar" className="border-t px-0 sm:px-0">
                Welche Quellen gerade antworten, siehst du in den Einstellungen.
                <Button asChild size="sm">
                  <Link href="/einstellungen">Quellen prüfen</Link>
                </Button>
              </Empty>
            )
          }
        </Load>
      </div>
    </div>
  );
}
