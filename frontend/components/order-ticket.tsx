"use client";

import { useQuery } from "@tanstack/react-query";
import { Calculator } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { CalculatorInput, CalculatorResult, Instrument, OrderInput, OrderOut, OrderPreview } from "@/lib/api-types";
import { ASSET_LABEL, money, number, percent, price, quantity } from "@/lib/format";
import { useQuote } from "@/lib/live";
import { useAction, usePortfolio, usePortfolios, useRiskSettings, useInstrument } from "@/lib/queries";
import { LivePrice, LiveQuality } from "./market";
import { RiskChecks } from "./risk-checks";
import { SymbolField } from "./symbol-search";
import { Button } from "./ui/button";
import { Field, NumberField, Select } from "./ui/field";
import { Badge, ErrorNote, Segments } from "./ui/misc";
import { Dialog } from "./ui/overlays";

export interface TicketDraft {
  instrument?: Instrument;
  side?: "buy" | "sell";
  type?: "market" | "limit" | "stop";
  limit?: number | null;
  stop?: number | null;
  target?: number | null;
  quantity?: number | null;
  portfolioId?: string;
}

const STATUS_TEXT: Record<string, string> = {
  filled: "Order ausgeführt",
  open: "Order ist aktiv und wartet auf den Kurs",
  rejected: "Order abgelehnt",
  expired: "Bestätigung abgelaufen",
  cancelled: "Order storniert",
};

function useCountdown(until: string | null | undefined) {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!until) return;
    const tick = () => setLeft(Math.max(0, Math.round((Date.parse(until) - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [until]);
  return left;
}

export function OrderTicket({ open, onOpenChange, draft }: { open: boolean; onOpenChange: (open: boolean) => void; draft: TicketDraft }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Paper-Order" description="Simulierter Handel mit Spielgeld. Es wird nichts an eine Börse gesendet.">
      {open && <TicketForm key={JSON.stringify(draft)} draft={draft} onDone={() => onOpenChange(false)} />}
    </Dialog>
  );
}

function TicketForm({ draft, onDone }: { draft: TicketDraft; onDone: () => void }) {
  const portfolios = usePortfolios();
  const settings = useRiskSettings();
  const accounts = (portfolios.data ?? []).filter((p) => p.kind === "paper");
  const [accountId, setAccountId] = useState(draft.portfolioId ?? "");
  const account = accounts.find((a) => a.id === accountId) ?? accounts[0];
  const portfolio = usePortfolio(account?.id);
  const base = account?.currency ?? "EUR";
  const [instrument, setInstrument] = useState<Instrument | null>(draft.instrument ?? null);
  const [side, setSide] = useState<"buy" | "sell">(draft.side ?? "buy");
  const [type, setType] = useState<"market" | "limit" | "stop">(draft.type ?? "market");
  const [limit, setLimit] = useState<number | null>(draft.limit ?? null);
  const [stop, setStop] = useState<number | null>(draft.stop ?? null);
  const [target, setTarget] = useState<number | null>(draft.target ?? null);
  const [units, setUnits] = useState<number | null>(draft.quantity ?? null);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [result, setResult] = useState<OrderOut | null>(null);
  const initial = useInstrument(instrument?.symbol ?? "").data?.quote ?? null;
  const quote = useQuote(instrument?.symbol ?? "", initial);
  const entry = type === "market" ? (quote?.price ?? null) : limit;
  const buying = side === "buy";
  const held = portfolio.data?.positions.find((p) => p.symbol === instrument?.symbol);

  // Eingaben für den Größenvorschlag beruhigen, damit nicht jeder Kurs-Tick eine Anfrage auslöst.
  const rounded = entry === null ? null : Number(entry.toPrecision(4));
  const sizable = buying && account && instrument && rounded && stop && stop < rounded && settings.data;
  const input: CalculatorInput | null = sizable
    ? { direction: "long", portfolio_id: account.id, equity: null, symbol: instrument.symbol, entry: rounded, stop, target: target && target > rounded ? target : null, currency: account.currency as CalculatorInput["currency"], risk_pct: settings.data!.risk_per_trade_pct, whole_units: false }
    : null;
  const sizing = useQuery({ queryKey: ["ticket-sizing", input], queryFn: () => api<CalculatorResult>("/risk/calculate", { body: input }), enabled: !!input, placeholderData: (previous) => previous });
  const suggested = input ? sizing.data?.sizing : undefined;

  const prepare = useAction(
    () =>
      api<OrderPreview>("/orders", {
        body: {
          portfolio_id: account!.id, symbol: instrument!.symbol, side, type, quantity: units!, limit_price: type === "market" ? null : limit,
          stop_loss: buying ? stop : null, take_profit: buying ? target : null, broker: "paper",
        } satisfies OrderInput,
      }),
    { quiet: true, onSuccess: setPreview },
  );
  const confirm = useAction(() => api<OrderOut>(`/orders/${preview!.order.id}/confirm`, { method: "POST" }), {
    quiet: true,
    refresh: [["portfolio"], ["orders"]],
    onSuccess: setResult,
  });
  const left = useCountdown(preview?.order.expires_at);
  const back = () => {
    if (preview && !result) void api(`/orders/${preview.order.id}/cancel`, { method: "POST" }).catch(() => undefined);
    setPreview(null);
    prepare.reset();
    confirm.reset();
  };

  if (result) {
    return (
      <div className="flex flex-col gap-4">
        <div>
          <p className={`text-base font-semibold ${result.status === "rejected" ? "text-down" : ""}`}>{STATUS_TEXT[result.status] ?? result.status}</p>
          {result.status === "filled" && (
            <p className="mt-1 text-muted-foreground">
              {quantity(result.quantity)} × {instrument?.name} zu {price(result.fill_price, instrument?.currency, instrument?.asset_class)}, Gebühr {money(result.fee, base)}
            </p>
          )}
          {result.status === "open" && <p className="mt-1 text-muted-foreground">Sie wird geprüft, sobald der Markt geöffnet ist und der Kurs passt. Verwalten kannst du sie unter Paper-Trading.</p>}
          {result.reason && <p className="mt-1">{result.reason}</p>}
        </div>
        <Button variant="primary" onClick={onDone}>
          Fertig
        </Button>
      </div>
    );
  }

  if (preview) {
    const { order, quote: at } = preview;
    const check = order.risk_check;
    const blocked = check?.allowed === false;
    return (
      <div className="flex flex-col gap-4">
        <div className="rounded-md border border-line bg-background px-4 py-3">
          <p className="text-base font-semibold">
            {order.side === "buy" ? "Kaufen" : "Verkaufen"}: {quantity(order.quantity)} × {instrument?.name}
          </p>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm [&_dd]:text-right [&_dd]:num [&_dt]:text-muted-foreground">
            <dt>{order.type === "market" ? "Kurs jetzt" : order.type === "limit" ? "Limit" : "Auslöser"}</dt>
            <dd>{price(order.limit_price ?? at.price, preview.currency, instrument?.asset_class)}</dd>
            <dt>Gegenwert</dt>
            <dd>{money(preview.estimated_value, base)}</dd>
            <dt>Gebühr (Annahme)</dt>
            <dd>{money(preview.estimated_fee, base)}</dd>
            {order.stop_loss !== null && (
              <>
                <dt>Stop-Loss</dt>
                <dd>{price(order.stop_loss, preview.currency, instrument?.asset_class)}</dd>
              </>
            )}
            {order.take_profit !== null && (
              <>
                <dt>Take-Profit</dt>
                <dd>{price(order.take_profit, preview.currency, instrument?.asset_class)}</dd>
              </>
            )}
            {check && (
              <>
                <dt>Verlust bis zum Stop</dt>
                <dd>
                  {money(check.trade_risk, base)} ({percent(check.trade_risk_pct)})
                </dd>
              </>
            )}
          </dl>
          {!preview.market_open && <p className="mt-2 text-xs text-warning">Der Markt ist geschlossen. Die Order wird nach der Öffnung geprüft.</p>}
        </div>
        {check && <RiskChecks check={check} />}
        {confirm.error && <ErrorNote error={confirm.error} />}
        <div className="flex gap-2">
          <Button className="flex-1" onClick={back}>
            Ändern
          </Button>
          <Button className="flex-1" variant="primary" disabled={blocked || left === 0} loading={confirm.isPending} onClick={() => confirm.mutate(undefined)}>
            {order.side === "buy" ? "Kauf bestätigen" : "Verkauf bestätigen"}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground" role="status">
          {blocked ? "Diese Order verletzt deine Risikolimits und lässt sich nicht bestätigen." : left > 0 ? `Bestätigung möglich für ${left} s` : "Zeit abgelaufen. Bitte über „Ändern“ neu prüfen."}
        </p>
      </div>
    );
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    prepare.mutate(undefined);
  };
  if (portfolios.data && !accounts.length) {
    return <ErrorNote error={new Error("Du hast kein Paper-Konto. Lege unter Portfolio eines an.")} />;
  }
  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segments label="Richtung" value={side} onChange={setSide} options={[["buy", "Kaufen"], ["sell", "Verkaufen"]]} />
        {instrument && (
          <span className="flex items-center gap-2">
            <LivePrice instrument={instrument} quote={initial} className="font-semibold" />
            <LiveQuality symbol={instrument.symbol} quote={initial} short />
          </span>
        )}
      </div>
      {draft.instrument ? (
        <p>
          <span className="font-medium">{draft.instrument.name}</span>{" "}
          <span className="text-muted-foreground">
            {draft.instrument.symbol}, {ASSET_LABEL[draft.instrument.asset_class]}
          </span>
        </p>
      ) : (
        <SymbolField value={instrument} onChange={setInstrument} />
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {accounts.length > 1 && (
          <Field label="Konto" className="sm:col-span-2">
            {(id) => (
              <Select id={id} value={account?.id} onChange={(e) => setAccountId(e.target.value)}>
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        )}
        <Field label="Orderart">
          {(id) => (
            <Select id={id} value={type} onChange={(e) => setType(e.target.value as typeof type)}>
              <option value="market">Market (sofort)</option>
              <option value="limit">Limit (Kurs oder besser)</option>
              <option value="stop">Stop (ab Auslöser)</option>
            </Select>
          )}
        </Field>
        {type !== "market" ? <NumberField label={type === "limit" ? "Limit" : "Auslöser"} unit={instrument?.currency} value={limit} onChange={setLimit} /> : <span className="max-sm:hidden" />}
        {buying && (
          <>
            <NumberField label="Stop-Loss" unit={instrument?.currency} value={stop} onChange={setStop} error={stop && entry && stop >= entry ? "Muss unter dem Einstieg liegen." : undefined} hint="Pflicht: begrenzt den Verlust" />
            <NumberField label="Take-Profit" unit={instrument?.currency} value={target} onChange={setTarget} error={target && entry && target <= entry ? "Muss über dem Einstieg liegen." : undefined} hint="Optional" />
          </>
        )}
        <NumberField
          label="Stück"
          className="sm:col-span-2"
          value={units}
          onChange={setUnits}
          hint={buying ? (units && entry ? `Gegenwert ≈ ${number(units * entry, 2)} ${instrument?.currency}` : undefined) : held ? `Im Bestand: ${quantity(held.quantity)}` : "Kein Bestand in diesem Konto"}
        />
      </div>
      {buying && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-raised px-3 py-2.5">
          {suggested ? (
            <>
              <span className="text-sm">
                <Badge tone="up" className="mr-2">
                  {percent(settings.data?.risk_per_trade_pct)} Risiko
                </Badge>
                {quantity(suggested.quantity)} Stück, {money(suggested.loss_at_stop, base)} Verlust am Stop
              </span>
              <Button size="sm" disabled={suggested.quantity <= 0} onClick={() => setUnits(Number(suggested.quantity.toFixed(6)))}>
                <Calculator /> Übernehmen
              </Button>
            </>
          ) : (
            <span className="text-xs text-muted-foreground">{sizing.error && input ? sizing.error.message : "Mit Stop-Loss berechnet Atlas die passende Stückzahl zu deinem Risiko."}</span>
          )}
        </div>
      )}
      {!buying && held && (
        <Button size="sm" className="self-start" onClick={() => setUnits(held.quantity)}>
          Gesamten Bestand
        </Button>
      )}
      {prepare.error && <ErrorNote error={prepare.error} />}
      <Button type="submit" variant="primary" loading={prepare.isPending} disabled={!account || !instrument || !units || units <= 0 || (type !== "market" && !limit)}>
        Order prüfen
      </Button>
    </form>
  );
}
