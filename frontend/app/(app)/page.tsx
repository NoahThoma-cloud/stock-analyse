"use client";

import { ArrowRight, BrainCircuit, Newspaper, Radar, Star } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { LimitBar, ToneScale } from "@/components/charts/bars";
import { EquityChart } from "@/components/equity";
import { Delta, DemoBadge, LiveDelta, LivePrice, LiveQuality, QualityBadge, Sparkline, SymbolLink, Ticking, TimeAgo } from "@/components/market";
import { SignalList } from "@/components/signals";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Select } from "@/components/ui/field";
import { Empty, Load, Table, Td, Th } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { AnalysisInfo, PortfolioView, RiskSettingsBody } from "@/lib/api-types";
import { money, number, percent } from "@/lib/format";
import { useAction, useAnalyses, useHistory, useNews, usePortfolio, usePortfolios, useRiskSettings, useSentiment, useSignals, useStatus, useWatchlist } from "@/lib/queries";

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

  return (
    <div className="grid gap-4 xl:grid-cols-12">
      <h1 className="sr-only">Dashboard</h1>
      <Card className="xl:col-span-8">
        <div className="flex flex-wrap items-start justify-between gap-4 px-4 pt-4">
          <div>
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              Gesamtwert
              {portfolio.data && <DemoBadge show={portfolio.data.is_demo} />}
            </div>
            {portfolio.data ? (
              <>
                <p className="mt-1 text-3xl font-semibold tracking-tight">
                  <Ticking value={portfolio.data.equity}>{money(portfolio.data.equity)}</Ticking>
                </p>
                <p className="mt-1 flex flex-wrap items-center gap-x-2 text-sm">
                  {portfolio.data.day_pnl === null ? (
                    <span className="text-muted-foreground">Tagesveränderung noch nicht verfügbar</span>
                  ) : (
                    <>
                      <Delta amount={portfolio.data.day_pnl} value={portfolio.data.day_pnl_pct} />
                      <span className="text-muted-foreground">{portfolio.data.day_basis && DAY_BASIS[portfolio.data.day_basis]}</span>
                    </>
                  )}
                </p>
              </>
            ) : (
              <div className="mt-2 h-16 w-56 animate-pulse rounded bg-raised" />
            )}
          </div>
          {portfolios.data && portfolios.data.length > 1 && (
            <Select
              aria-label="Depot"
              className="w-auto"
              value={active?.id}
              onChange={(e) => {
                setChosen(e.target.value);
                localStorage.setItem(STORAGE, e.target.value);
              }}
            >
              {portfolios.data.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
          )}
        </div>
        <CardBody className="pt-3">
          <Load query={history} rows={5}>
            {(data) => <EquityChart history={data} className="h-56" />}
          </Load>
          <Load query={portfolio} rows={1}>
            {(p) => <Figures portfolio={p} />}
          </Load>
        </CardBody>
      </Card>

      <Card className="xl:col-span-4">
        <CardHeader title="Portfoliorisiko" actions={<MoreLink href="/risiko">Rechner und Limits</MoreLink>} />
        <CardBody>
          <Load query={portfolio} rows={5}>
            {(p) => <RiskPanel portfolio={p} limits={settings.data} drawdown={history.data?.drawdown?.current_drawdown_pct} />}
          </Load>
        </CardBody>
      </Card>

      <div className="grid content-start grid-cols-1 gap-4 xl:col-span-7">
        {!!portfolio.data?.positions.length && <Positions portfolio={portfolio.data} />}
        <Watchlist />
        <MarketBrief />
      </div>
      <div className="grid content-start grid-cols-1 gap-4 xl:col-span-5">
        <SentimentCard />
        <SignalsCard />
        <NewsCard />
      </div>
    </div>
  );
}

const MoreLink = ({ href, children }: { href: string; children: string }) => (
  <Link href={href} className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
    {children} <ArrowRight className="size-3.5" aria-hidden />
  </Link>
);

function Figures({ portfolio: p }: { portfolio: PortfolioView }) {
  const items = [
    ["Gewinn / Verlust gesamt", <Delta key="v" amount={p.total_pnl} />],
    ["Rendite", p.total_return_pct === null ? "–" : <Delta key="v" value={p.total_return_pct} />],
    ["Verfügbares Kapital", money(p.cash)],
    ["Offene Positionen", number(p.positions.length, 0)],
  ] as const;
  return (
    <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 border-t pt-4 md:grid-cols-4">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="num mt-1 text-lg font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function RiskPanel({ portfolio: p, limits, drawdown }: { portfolio: PortfolioView; limits?: RiskSettingsBody; drawdown?: number }) {
  if (!limits) return null;
  const crypto = p.equity > 0 ? (p.positions.filter((x) => x.asset_class === "crypto").reduce((sum, x) => sum + x.value, 0) / p.equity) * 100 : 0;
  const loss = p.day_pnl_pct !== null && p.day_pnl_pct < 0 ? -p.day_pnl_pct : 0;
  const unprotected = p.positions.filter((x) => x.stop_loss === null).length;
  return (
    <div className="flex flex-col gap-4">
      <LimitBar label="Offenes Risiko bis zu den Stops" value={p.open_risk_pct ?? 0} limit={limits.max_open_risk_pct} hint={`${money(p.open_risk)} Verlust, wenn alle Stops ausgelöst werden`} />
      <LimitBar label="Größte Position" value={Math.max(0, ...p.positions.map((x) => x.weight_pct))} limit={limits.max_position_pct} />
      <LimitBar label="Krypto-Anteil" value={crypto} limit={limits.max_crypto_pct} />
      <LimitBar label="Tagesverlust" value={loss} limit={limits.daily_loss_limit_pct} />
      <dl className="grid grid-cols-2 gap-4 border-t pt-4 text-sm">
        <div>
          <dt className="text-xs text-muted-foreground">Investiert</dt>
          <dd className="num mt-0.5 font-medium">{percent(p.exposure_pct, { digits: 1 })}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Unter Höchststand</dt>
          <dd className="num mt-0.5 font-medium">{percent(drawdown === undefined ? null : -Math.abs(drawdown), { digits: 1 })}</dd>
        </div>
      </dl>
      {unprotected > 0 && <p className="text-xs text-warning">{unprotected === 1 ? "Eine Position hat keinen Stop-Loss" : `${unprotected} Positionen haben keinen Stop-Loss`} und zählt mit vollem Wert zum Risiko.</p>}
    </div>
  );
}

function Positions({ portfolio }: { portfolio: PortfolioView }) {
  const rows = [...portfolio.positions].sort((a, b) => b.value - a.value);
  return (
    <Card>
      <CardHeader title="Offene Positionen" hint={rows.length > 5 ? `5 größte von ${rows.length}` : undefined} actions={<MoreLink href="/portfolio">Portfolio</MoreLink>} />
      <Table>
        <thead>
          <tr>
            <Th>Wert</Th>
            <Th right>Bestand</Th>
            <Th right className="max-sm:hidden">Anteil</Th>
            <Th right>Gewinn / Verlust</Th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 5).map((p) => (
            <tr key={p.id} className="hover:bg-raised/40">
              <Td className="max-w-52 max-sm:max-w-32">
                <SymbolLink symbol={p.symbol} name={p.name} assetClass={p.asset_class} />
              </Td>
              <Td right className="font-medium">{money(p.value)}</Td>
              <Td right className="max-sm:hidden">{percent(p.weight_pct, { digits: 1 })}</Td>
              <Td right>
                <Delta amount={p.pnl} value={p.pnl_pct} />
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}

function Watchlist() {
  const list = useWatchlist();
  return (
    <Card>
      <CardHeader title="Watchlist" actions={<MoreLink href="/maerkte">Märkte</MoreLink>} />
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
                  <tr key={row.instrument.symbol} className="hover:bg-raised/40">
                    <Td className="max-w-52 max-sm:max-w-32">
                      <SymbolLink symbol={row.instrument.symbol} name={row.instrument.name} assetClass={row.instrument.asset_class} />
                    </Td>
                    <Td className="max-sm:hidden">
                      <Sparkline values={row.spark} />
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
              Markiere Werte in der Marktübersicht mit dem Stern.
              <Button asChild size="sm">
                <Link href="/maerkte">Zu den Märkten</Link>
              </Button>
            </Empty>
          )
        }
      </Load>
    </Card>
  );
}

function SentimentCard() {
  const sentiment = useSentiment();
  return (
    <Card>
      <CardHeader title="Marktstimmung" hint="aus Tageskerzen berechnet" />
      <CardBody>
        <Load query={sentiment} rows={3}>
          {(groups) => (
            <div className="grid gap-5 sm:grid-cols-2">
              {groups.map((group) => (
                <div key={group.group}>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="text-muted-foreground">{group.group}</span>
                    <span className="font-medium">
                      {group.label} {group.score !== null && <span className="num text-muted-foreground">{group.score}/100</span>}
                    </span>
                  </div>
                  {group.score !== null && (
                    <>
                      <div className="my-3">
                        <ToneScale value={group.score} label={`Stimmung ${group.group}`} />
                      </div>
                      <ul className="flex flex-col gap-1 text-xs text-muted-foreground">
                        {group.is_demo && (
                          <li>
                            <DemoBadge />
                          </li>
                        )}
                        {group.parts.map((part) => (
                          <li key={part.label}>{part.detail}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}
        </Load>
      </CardBody>
    </Card>
  );
}

function SignalsCard() {
  const signals = useSignals({ min_quality: 50, limit: 40 });
  return (
    <Card>
      <CardHeader title="Aktuelle Signale" hint="Qualität ab 50" actions={<MoreLink href="/scanner">Scanner</MoreLink>} />
      <Load query={signals} rows={5}>
        {(rows) =>
          rows.length ? (
            <div className="border-t">
              <SignalList signals={[...rows].sort((a, b) => b.quality - a.quality).slice(0, 5)} compact />
            </div>
          ) : (
            <Empty icon={Radar} title="Keine Signale mit dieser Qualität">
              Der Scanner prüft die Märkte laufend. Schwächere Signale findest du im Scanner.
            </Empty>
          )
        }
      </Load>
    </Card>
  );
}

function MarketBrief() {
  const analyses = useAnalyses();
  const status = useStatus();
  const latest = analyses.data?.find((a) => a.kind === "market" && a.status !== "failed");
  const start = useAction(() => api<AnalysisInfo>("/analyses", { body: { kind: "market" } }), { refresh: [["analyses"]], success: "Marktüberblick wird erstellt" });
  const ai = status.data?.ai_enabled;
  return (
    <Card>
      <CardHeader
        title={ai ? "KI-Marktüberblick" : "Marktüberblick"}
        hint={status.data && !ai ? "regelbasiert, KI nicht eingerichtet" : undefined}
        actions={
          <Button size="sm" loading={start.isPending || latest?.status === "running"} onClick={() => start.mutate(undefined)}>
            {latest ? "Aktualisieren" : "Erstellen"}
          </Button>
        }
      />
      <CardBody>
        <Load query={analyses} rows={2}>
          {() =>
            latest ? (
              <div>
                <Link href={`/analyst?id=${latest.id}`} className="text-base font-medium hover:text-primary">
                  {latest.headline ?? "Überblick wird erstellt …"}
                </Link>
                <p className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
                  <TimeAgo value={latest.created_at} />
                  <DemoBadge show={latest.is_demo} />
                  <MoreLink href={`/analyst?id=${latest.id}`}>Ganzen Bericht lesen</MoreLink>
                </p>
              </div>
            ) : (
              <p className="flex items-start gap-2 text-muted-foreground">
                <BrainCircuit className="mt-0.5 size-4 shrink-0" aria-hidden />
                {ai ? "Claude fasst Marktbreite, Trends, Nachrichten und Makrolage zusammen." : "Fasst Marktbreite, Trend und Momentum nach festen Regeln zusammen. Mit einem Anthropic-Schlüssel übernimmt Claude die Einordnung."}
              </p>
            )
          }
        </Load>
      </CardBody>
    </Card>
  );
}

function NewsCard() {
  const news = useNews();
  return (
    <Card>
      <CardHeader title="Marktnachrichten" />
      <Load query={news} rows={4}>
        {(items) =>
          items.length ? (
            <ul className="scroll-thin max-h-80 divide-y overflow-y-auto border-t">
              {items.slice(0, 20).map((item) => (
                <li key={`${item.title}${item.published_at}`} className="px-4 py-3">
                  {item.url ? (
                    <a href={item.url} target="_blank" rel="noreferrer noopener" className="font-medium hover:text-primary">
                      {item.title}
                    </a>
                  ) : (
                    <span className="font-medium">{item.title}</span>
                  )}
                  <p className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                    {item.source} · <TimeAgo value={item.published_at} />
                    {item.is_demo && <QualityBadge data={{ quality: "demo" }} />}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <Empty icon={Newspaper} title="Keine Nachrichten verfügbar">
              Prüfe die Nachrichtenquellen unter Einstellungen.
            </Empty>
          )
        }
      </Load>
    </Card>
  );
}
