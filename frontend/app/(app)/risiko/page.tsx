"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import { LimitBar } from "@/components/charts/bars";
import { DemoNotice } from "@/components/market";
import { OrderTicket } from "@/components/order-ticket";
import { RiskChecks } from "@/components/risk-checks";
import { SymbolField } from "@/components/symbol-search";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, NumberField, Select } from "@/components/ui/field";
import { Badge, ErrorNote, Load, PageHeader, Segments } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { CalculatorInput, CalculatorResult, Instrument } from "@/lib/api-types";
import { CURRENCIES, type Currency } from "@/lib/currency";
import { money, number, percent, price, quantity, roundPrice } from "@/lib/format";
import { useQuote } from "@/lib/live";
import { useAnalytics, useInstrument, usePortfolio, usePortfolios, useRiskSettings } from "@/lib/queries";

const LIMITED: Record<string, string> = {
  risk: "Begrenzt durch dein Risiko pro Trade",
  max_position: "Begrenzt durch die maximale Positionsgröße",
  cash: "Begrenzt durch das verfügbare Kapital",
  minimum: "Für eine ganze Einheit reicht das Budget nicht",
};
const PRESETS = [0.5, 0.75, 1] as const;

export default function RiskPage() {
  return (
    <>
      <PageHeader title="Risiko" description="Zuerst den Verlust festlegen, dann die Stückzahl. Empfohlen sind 0,5 bis 1 % des Kapitals pro Trade." />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <Calculator />
        <Exposure />
      </div>
    </>
  );
}

function Calculator() {
  const portfolios = usePortfolios();
  const settings = useRiskSettings();
  const [source, setSource] = useState("");
  const [equity, setEquity] = useState<number | null>(5000);
  const [own, setOwn] = useState<Currency>("EUR");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [direction, setDirection] = useState<"long" | "short">("long");
  const [entry, setEntry] = useState<number | null>(null);
  const [stop, setStop] = useState<number | null>(null);
  const [target, setTarget] = useState<number | null>(null);
  const [risk, setRisk] = useState<number | null>(null);
  const [whole, setWhole] = useState(false);
  const [ticket, setTicket] = useState(false);
  const info = useInstrument(instrument?.symbol ?? "");
  const quote = useQuote(instrument?.symbol ?? "", info.data?.quote);
  const depot = source === "own" ? null : (portfolios.data?.find((p) => p.id === source) ?? portfolios.data?.[0]);
  const base = (depot?.currency as Currency | undefined) ?? own;
  const riskPct = risk ?? settings.data?.risk_per_trade_pct ?? null;
  useEffect(() => {
    if (instrument) setWhole(instrument.asset_class === "stock");
  }, [instrument]);

  const wrongSide = entry !== null && stop !== null && (direction === "long" ? stop >= entry : stop <= entry);
  const input: CalculatorInput | null =
    entry && stop && riskPct && !wrongSide && (depot || equity)
      ? { direction, portfolio_id: depot?.id ?? null, equity: depot ? null : equity, currency: base, symbol: instrument?.symbol ?? null, entry, stop, target, risk_pct: riskPct, whole_units: whole }
      : null;
  const [settled, setSettled] = useState(input);
  const key = JSON.stringify(input);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(JSON.parse(key) as CalculatorInput | null), 250);
    return () => clearTimeout(timer);
  }, [key]);
  const result = useQuery({ queryKey: ["calculator", settled], queryFn: () => api<CalculatorResult>("/risk/calculate", { body: settled }), enabled: !!settled, retry: false, placeholderData: (previous) => previous });
  const unit = instrument?.currency ?? base;
  const paper = portfolios.data?.some((p) => p.kind === "paper");

  return (
    <Card>
      <CardHeader title="Positionsgrößen-Rechner" actions={<Segments label="Richtung" value={direction} onChange={setDirection} options={[["long", "Long"], ["short", "Short"]]} />} />
      <CardBody className="grid gap-x-8 gap-y-6 lg:grid-cols-2">
        <div className="grid content-start gap-4 sm:grid-cols-2">
          <Field label="Kapital aus" className={source === "own" ? "" : "sm:col-span-2"}>
            {(id) => (
              <Select id={id} value={source === "own" ? "own" : (depot?.id ?? "")} onChange={(e) => setSource(e.target.value)}>
                {portfolios.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
                <option value="own">Eigener Betrag</option>
              </Select>
            )}
          </Field>
          {source === "own" && (
            <>
              <NumberField label="Kapital" unit={own} value={equity} onChange={setEquity} />
              <Field label="Währung" className="sm:col-span-2">
                {(id) => (
                  <Select id={id} value={own} onChange={(e) => setOwn(e.target.value as Currency)}>
                    {CURRENCIES.map(([code, label]) => (
                      <option key={code} value={code}>
                        {label}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </>
          )}
          <SymbolField label="Instrument (optional)" value={instrument} onChange={setInstrument} hint={`Ohne Auswahl rechnet Atlas in ${base}`} className="sm:col-span-2" />
          <NumberField
            label="Einstieg"
            unit={unit}
            value={entry}
            onChange={setEntry}
            hint={
              quote ? (
                <button type="button" className="underline underline-offset-2 hover:text-foreground" onClick={() => setEntry(roundPrice(quote.price, instrument?.asset_class))}>
                  Kurs {price(quote.price, quote.currency, instrument?.asset_class)} übernehmen
                </button>
              ) : undefined
            }
          />
          <NumberField label="Stop-Loss" unit={unit} value={stop} onChange={setStop} error={wrongSide ? (direction === "long" ? "Muss unter dem Einstieg liegen." : "Muss über dem Einstieg liegen.") : undefined} />
          <NumberField label="Kursziel (optional)" unit={unit} value={target} onChange={setTarget} />
          <NumberField label="Risiko pro Trade" unit="%" value={riskPct} onChange={setRisk} error={riskPct && riskPct > 2 ? "Mehr als 2 % pro Trade lässt Atlas nicht zu." : undefined} />
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            {PRESETS.map((p) => (
              <Button key={p} size="sm" aria-pressed={riskPct === p} className={riskPct === p ? "border-primary" : ""} onClick={() => setRisk(p)}>
                {percent(p, { digits: p === 1 ? 0 : p === 0.5 ? 1 : 2 })}
              </Button>
            ))}
            <label className="ml-auto flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 accent-primary" checked={whole} onChange={(e) => setWhole(e.target.checked)} />
              Nur ganze Stücke
            </label>
          </div>
        </div>
        <div className="rounded-md border border-line bg-background p-5" aria-live="polite">
          {result.error && input ? (
            <ErrorNote error={result.error} />
          ) : result.data && input ? (
            <Result data={result.data} unit={unit} instrument={instrument} onOrder={direction === "long" && paper && instrument && riskPct && riskPct <= 2 ? () => setTicket(true) : undefined} />
          ) : (
            <div className="text-muted-foreground">
              <p>Gib Einstieg und Stop-Loss ein.</p>
              <p className="mt-1 text-xs">Aus dem Abstand ergibt sich die Stückzahl.</p>
            </div>
          )}
        </div>
      </CardBody>
      {instrument && result.data && <OrderTicket open={ticket} onOpenChange={setTicket} draft={{ instrument, stop, target, type: "limit", limit: entry, quantity: result.data.sizing.quantity }} />}
    </Card>
  );
}

function Result({ data, unit, instrument, onOrder }: { data: CalculatorResult; unit: string; instrument: Instrument | null; onOrder?: () => void }) {
  const s = data.sizing;
  const cash = (value: number | null) => money(value, data.currency);
  const rows: [string, string][] = [
    ["Verlust am Stop, inkl. Kosten", `${cash(s.loss_at_stop)} (${percent(s.loss_at_stop_pct)})`],
    ["Risikobudget", cash(s.risk_budget)],
    ["Stop-Abstand", `${price(s.stop_distance, unit, instrument?.asset_class)} (${percent(s.stop_distance_pct)})`],
    ["Positionswert", `${cash(s.position_value)} (${percent(s.position_pct, { digits: 1 })})`],
    ["Gewinn am Ziel", cash(s.gain_at_target)],
    ["Chance/Risiko brutto", s.risk_reward === null ? "–" : `${number(s.risk_reward, 2)} : 1`],
    ["Chance/Risiko nach Kosten", s.risk_reward_net === null ? "–" : `${number(s.risk_reward_net, 2)} : 1`],
    ["Nötige Trefferquote", s.break_even_hit_rate === null ? "–" : percent(s.break_even_hit_rate * 100, { digits: 0 })],
  ];
  return (
    <div className="flex flex-col gap-4">
      <div>
        <p className="text-xs text-muted-foreground">Passende Stückzahl</p>
        <p className="num mt-1 text-4xl font-medium tracking-tight">{quantity(s.quantity)}</p>
        <Badge className="mt-2" tone={s.limited_by === "risk" ? "neutral" : "warning"}>
          {LIMITED[s.limited_by]}
        </Badge>
      </div>
      <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 border-t pt-3 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="num text-right">{value}</dd>
          </div>
        ))}
      </dl>
      {data.check && (
        <div className="border-t pt-3">
          <h3 className="mb-2 text-xs text-muted-foreground">Prüfung gegen deine Limits</h3>
          <RiskChecks check={data.check} />
        </div>
      )}
      {data.fx !== 1 && (
        <p className="text-xs text-muted-foreground">
          Umgerechnet mit 1 {unit} = {number(data.fx, 4)} {data.currency}{data.fx_source && ` (${data.fx_source})`}.
        </p>
      )}
      {data.is_demo && <DemoNotice />}
      {onOrder && (
        <Button variant="primary" disabled={s.quantity <= 0} onClick={onOrder}>
          Als Paper-Order vorbereiten
        </Button>
      )}
    </div>
  );
}

function Exposure() {
  const portfolios = usePortfolios();
  const [chosen, setChosen] = useState("");
  const active = portfolios.data?.find((p) => p.id === chosen) ?? portfolios.data?.[0];
  const portfolio = usePortfolio(active?.id);
  const analytics = useAnalytics(active?.id);
  const settings = useRiskSettings();
  const limits = settings.data;
  return (
    <div className="grid content-start grid-cols-1 gap-4">
      <Card>
        <CardHeader
          title="Auslastung der Limits"
          actions={
            (portfolios.data?.length ?? 0) > 1 && (
              <Select aria-label="Depot" className="h-8 w-auto text-xs" value={active?.id} onChange={(e) => setChosen(e.target.value)}>
                {portfolios.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )
          }
        />
        <CardBody>
          <Load query={portfolio} rows={4}>
            {(p) =>
              limits && (
                <div className="flex flex-col gap-4">
                  <LimitBar label="Offenes Risiko" value={p.open_risk_pct ?? 0} limit={limits.max_open_risk_pct} />
                  <LimitBar label="Größte Position" value={Math.max(0, ...p.positions.map((x) => x.weight_pct))} limit={limits.max_position_pct} />
                  <LimitBar label="Krypto-Anteil" value={p.equity ? (p.positions.filter((x) => x.asset_class === "crypto").reduce((a, x) => a + x.value, 0) / p.equity) * 100 : 0} limit={limits.max_crypto_pct} />
                  <LimitBar label="Tagesverlust" value={Math.max(0, -(p.day_pnl_pct ?? 0))} limit={limits.daily_loss_limit_pct} />
                  <p className="text-xs text-muted-foreground">
                    Paper-Orders, die ein Limit überschreiten, lassen sich nicht bestätigen.{" "}
                    <Link href="/einstellungen" className="underline underline-offset-2 hover:text-foreground">
                      Limits anpassen
                    </Link>
                  </p>
                </div>
              )
            }
          </Load>
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Verlustrisiko pro Tag" />
        <CardBody>
          <Load query={analytics} rows={4}>
            {(a) =>
              a.risk ? (
                <>
                  <dl className="grid grid-cols-[1fr_auto] gap-y-2 text-sm">
                    <dt className="text-muted-foreground">Value at Risk 95 %</dt>
                    <dd className="num text-right font-medium">{money(a.var95_amount, active?.currency)}</dd>
                    <dt className="text-muted-foreground">Value at Risk 99 %</dt>
                    <dd className="num text-right font-medium">{money(a.var99_amount, active?.currency)}</dd>
                    <dt className="text-muted-foreground">Expected Shortfall 95 %</dt>
                    <dd className="num text-right font-medium">{money(a.es95_amount, active?.currency)}</dd>
                    <dt className="text-muted-foreground">Volatilität pro Jahr</dt>
                    <dd className="num text-right font-medium">{percent(a.risk.volatility_annual_pct, { digits: 1 })}</dd>
                    <dt className="text-muted-foreground">Größter Rückgang</dt>
                    <dd className="num text-right font-medium">{a.risk.drawdown ? percent(-Math.abs(a.risk.drawdown.max_drawdown_pct), { digits: 1 }) : "–"}</dd>
                  </dl>
                  <p className="mt-3 text-xs text-muted-foreground">Historische Simulation über {a.risk.observations} Handelstage. Korrelationen findest du im Portfolio unter Risiko.</p>
                </>
              ) : (
                <p className="text-muted-foreground">{a.risk_note}</p>
              )
            }
          </Load>
        </CardBody>
      </Card>
    </div>
  );
}
