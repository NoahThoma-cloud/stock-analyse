"use client";

import { Briefcase, ChevronDown, EllipsisVertical, Pencil, Plus, Trash2, WalletMinimal } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { BarList, CorrelationMatrix, ShareBar } from "@/components/charts/bars";
import { DrawdownChart, EquityChart } from "@/components/equity";
import { Delta, DemoBadge, DemoNotice, QualityBadge, SymbolLink } from "@/components/market";
import { OrderTicket, type TicketDraft } from "@/components/order-ticket";
import { SymbolField } from "@/components/symbol-search";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, NumberField, Select } from "@/components/ui/field";
import { Badge, Empty, ErrorNote, Load, PageHeader, Segments, Table, Td, Th } from "@/components/ui/misc";
import { Dialog, Menu, MenuContent, MenuItem, MenuTrigger, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlays";
import { api } from "@/lib/api";
import type { Instrument, PortfolioAnalytics, PortfolioInfo, PortfolioView, PositionView } from "@/lib/api-types";
import { CURRENCIES, type Currency, DepotCurrency, useMoney } from "@/lib/currency";
import { ASSET_COLOR, ASSET_LABEL, money, number, percent, price, quantity } from "@/lib/format";
import { useAction, useAnalytics, useHistory, usePortfolio, usePortfolios } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Modal = { kind: "create" } | { kind: "cash" } | { kind: "rename" } | { kind: "delete" } | { kind: "add" } | { kind: "edit"; position: PositionView } | { kind: "close"; position: PositionView } | { kind: "remove"; position: PositionView } | null;
const REFRESH = [["portfolio"], ["portfolios"]];

export default function PortfolioPage() {
  const portfolios = usePortfolios();
  const [chosen, setChosen] = useState<string | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [ticket, setTicket] = useState<TicketDraft | null>(null);
  const active = portfolios.data?.find((p) => p.id === chosen) ?? portfolios.data?.[0];
  const portfolio = usePortfolio(active?.id);
  const analytics = useAnalytics(active?.id);
  const history = useHistory(active?.id);
  const paper = active?.kind === "paper";
  const close = () => setModal(null);

  if (portfolios.data?.length === 0) {
    return (
      <>
        <PageHeader title="Portfolio" />
        <Card>
          <Empty icon={Briefcase} title="Noch kein Depot">
            Lege ein eigenes Depot an, um deine realen Bestände zu verfolgen, oder ein Paper-Konto zum Üben.
            <Button variant="primary" onClick={() => setModal({ kind: "create" })}>
              Depot anlegen
            </Button>
          </Empty>
        </Card>
        {modal?.kind === "create" && <CreateDialog onClose={close} onCreated={setChosen} />}
      </>
    );
  }
  return (
    <DepotCurrency value={portfolio.data?.base_currency ?? active?.currency ?? "EUR"}>
      <PageHeader title="Portfolio">
        <Select aria-label="Depot" className="w-auto min-w-44" value={active?.id ?? ""} onChange={(e) => setChosen(e.target.value)}>
          {portfolios.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        <Button onClick={() => setModal({ kind: "create" })}>
          <Plus /> Depot
        </Button>
        <Menu>
          <MenuTrigger asChild>
            <Button disabled={!portfolio.data}>
              Verwalten <ChevronDown />
            </Button>
          </MenuTrigger>
          <MenuContent>
            <MenuItem onSelect={() => setModal({ kind: "cash" })}>
              <WalletMinimal /> Ein- oder auszahlen
            </MenuItem>
            <MenuItem onSelect={() => setModal({ kind: "rename" })}>
              <Pencil /> Umbenennen
            </MenuItem>
            <MenuItem onSelect={() => setModal({ kind: "delete" })} className="text-down">
              <Trash2 /> Löschen
            </MenuItem>
          </MenuContent>
        </Menu>
        <Button variant="primary" disabled={!portfolio.data} onClick={() => (paper ? setTicket({ portfolioId: active?.id }) : setModal({ kind: "add" }))}>
          {paper ? "Paper-Order" : "Position erfassen"}
        </Button>
      </PageHeader>

      <Load query={portfolio} rows={8}>
        {(p) => (
          <div className="grid grid-cols-1 gap-4">
            <Summary portfolio={p} />
            <Tabs defaultValue="positions">
              <TabsList className="mb-4">
                <TabsTrigger value="positions">Positionen</TabsTrigger>
                <TabsTrigger value="allocation">Aufteilung</TabsTrigger>
                <TabsTrigger value="performance">Verlauf</TabsTrigger>
                <TabsTrigger value="risk">Risiko und Korrelation</TabsTrigger>
              </TabsList>
              <TabsContent value="positions">
                <Positions portfolio={p} onEdit={(position) => setModal({ kind: "edit", position })} onClose={(position) => setModal({ kind: "close", position })} onRemove={(position) => setModal({ kind: "remove", position })} onSell={(draft) => setTicket(draft)} onAdd={() => (paper ? setTicket({ portfolioId: p.id }) : setModal({ kind: "add" }))} />
              </TabsContent>
              <TabsContent value="allocation">
                <Load query={analytics} rows={6}>
                  {(a) => <Allocation analytics={a} />}
                </Load>
              </TabsContent>
              <TabsContent value="performance">
                <Load query={history} rows={6}>
                  {(h) => (
                    <div className="grid gap-4 xl:grid-cols-2">
                      <Card>
                        <CardHeader title="Depotwert" actions={<DemoBadge show={h.is_demo} />} />
                        <CardBody>
                          <EquityChart history={h} className="h-64" />
                        </CardBody>
                      </Card>
                      <Card>
                        <CardHeader title="Drawdown" hint={h.drawdown ? `größter Rückgang ${percent(-Math.abs(h.drawdown.max_drawdown_pct), { digits: 1 })}` : undefined} />
                        <CardBody>
                          {h.points.length > 1 ? <DrawdownChart time={h.points.map((x) => x.time)} curve={h.points.map((x) => x.index)} className="h-64" /> : <p className="py-10 text-muted-foreground">Benötigt mindestens zwei Bewertungen.</p>}
                          <p className="mt-2 text-xs text-muted-foreground">Um Ein- und Auszahlungen bereinigt.</p>
                        </CardBody>
                      </Card>
                    </div>
                  )}
                </Load>
              </TabsContent>
              <TabsContent value="risk">
                <Load query={analytics} rows={6}>
                  {(a) => <RiskTab analytics={a} />}
                </Load>
              </TabsContent>
            </Tabs>
            {modal?.kind === "cash" && <CashDialog portfolio={p} onClose={close} />}
            {modal?.kind === "rename" && <RenameDialog portfolio={p} onClose={close} />}
            {modal?.kind === "delete" && <DeleteDialog portfolio={p} onClose={close} onDeleted={() => setChosen(null)} />}
            {modal?.kind === "add" && <PositionDialog portfolio={p} onClose={close} />}
            {modal?.kind === "edit" && <EditDialog portfolio={p} position={modal.position} onClose={close} />}
            {modal?.kind === "close" && <CloseDialog portfolio={p} position={modal.position} onClose={close} />}
            {modal?.kind === "remove" && <RemoveDialog portfolio={p} position={modal.position} onClose={close} />}
          </div>
        )}
      </Load>
      {modal?.kind === "create" && <CreateDialog onClose={close} onCreated={setChosen} />}
      <OrderTicket open={!!ticket} onOpenChange={(o) => !o && setTicket(null)} draft={ticket ?? {}} />
    </DepotCurrency>
  );
}

function Summary({ portfolio: p }: { portfolio: PortfolioView }) {
  const money = useMoney();
  const items: [string, ReactNode][] = [
    ["Gesamtwert", <span key="v" className="text-2xl font-medium tracking-tight">{money(p.equity)}</span>],
    ["Heute", p.day_pnl === null ? "–" : <Delta key="v" amount={p.day_pnl} value={p.day_pnl_pct} />],
    ["Gewinn / Verlust", <Delta key="v" amount={p.total_pnl} value={p.total_return_pct} />],
    ["davon realisiert", <Delta key="v" amount={p.realized_pnl} />],
    ["Investiert", `${money(p.positions_value)} (${percent(p.exposure_pct, { digits: 0 })})`],
    ["Bargeld", money(p.cash)],
  ];
  return (
    <Card className="p-5 sm:p-6">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">{p.name}</h2>
        <Badge>{p.kind === "paper" ? "Paper-Konto" : "Eigenes Depot"}</Badge>
        <DemoBadge show={p.is_demo} />
        {p.has_stale && <Badge tone="warning">Teilweise veraltete Kurse</Badge>}
      </div>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-3 xl:flex xl:justify-between">
        {items.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="num mt-1 flex h-7 items-end font-medium whitespace-nowrap">{value}</dd>
          </div>
        ))}
      </dl>
      {p.unpriced.length > 0 && <p className="mt-3 text-xs text-warning">Ohne aktuellen Kurs, zum Kaufwert bewertet: {p.unpriced.join(", ")}</p>}
    </Card>
  );
}

interface PositionsProps {
  portfolio: PortfolioView;
  onEdit: (p: PositionView) => void;
  onClose: (p: PositionView) => void;
  onRemove: (p: PositionView) => void;
  onSell: (draft: TicketDraft) => void;
  onAdd: () => void;
}

const asInstrument = (p: PositionView): Instrument => ({ symbol: p.symbol, name: p.name, asset_class: p.asset_class as Instrument["asset_class"], currency: p.currency, exchange: null, sector: p.sector, provider_symbols: {} });

function Positions({ portfolio, onEdit, onClose, onRemove, onSell, onAdd }: PositionsProps) {
  const money = useMoney();
  if (!portfolio.positions.length) {
    return (
      <Card>
        <Empty icon={Briefcase} title="Noch keine Positionen">
          {portfolio.kind === "paper" ? "Eröffne eine simulierte Position über eine Paper-Order. Atlas prüft dabei deine Risikolimits." : "Erfasse deine Bestände mit Stückzahl und Kaufkurs."}
          <Button variant="primary" onClick={onAdd}>
            {portfolio.kind === "paper" ? "Paper-Order" : "Position erfassen"}
          </Button>
        </Empty>
      </Card>
    );
  }
  return (
    <Card>
      <Table>
        <thead>
          <tr>
            <Th>Wert</Th>
            <Th right className="max-sm:hidden">Stück</Th>
            <Th right className="max-sm:hidden">Kaufkurs</Th>
            <Th right className="max-sm:hidden">Kurs</Th>
            <Th right>Wert ({portfolio.base_currency})</Th>
            <Th right>
              <span className="sm:hidden">Ergebnis</span>
              <span className="max-sm:hidden">Gewinn / Verlust</span>
            </Th>
            <Th right className="max-lg:hidden">Heute</Th>
            <Th right className="max-md:hidden">Anteil</Th>
            <Th right className="max-lg:hidden">Stop / Ziel</Th>
            <Th aria-label="Aktionen" />
          </tr>
        </thead>
        <tbody>
          {portfolio.positions.map((p) => (
            <tr key={p.id} className="hover:bg-raised/40">
              <Td className="max-w-56 max-sm:max-w-34">
                <SymbolLink symbol={p.symbol} name={p.name} assetClass={p.asset_class} />
                <span className="num block text-xs text-muted-foreground sm:hidden">{quantity(p.quantity)} Stück</span>
              </Td>
              <Td right className="max-sm:hidden">{quantity(p.quantity)}</Td>
              <Td right className="max-sm:hidden">{price(p.avg_price, p.currency, p.asset_class)}</Td>
              <Td right className="max-sm:hidden">
                <span className="mb-0.5 block">{p.price === null ? "–" : price(p.price, p.currency, p.asset_class)}</span>
                {p.quote ? <QualityBadge data={p.quote} short /> : <span className="text-2xs text-warning">{p.error}</span>}
              </Td>
              <Td right className="font-medium">{money(p.value)}</Td>
              <Td right>
                <span className="flex flex-col items-end">
                  <Delta amount={p.pnl} />
                  <span className="text-xs text-muted-foreground">{percent(p.pnl_pct, { signed: true })}</span>
                </span>
              </Td>
              <Td right className="max-lg:hidden">
                <Delta value={p.day_change_pct} />
              </Td>
              <Td right className="max-md:hidden">{percent(p.weight_pct, { digits: 1 })}</Td>
              <Td right className="max-lg:hidden">
                <span className={cn("block", p.stop_loss === null && "text-warning")}>{p.stop_loss === null ? "kein Stop" : price(p.stop_loss, undefined, p.asset_class)}</span>
                <span className="block text-xs text-muted-foreground">{p.take_profit === null ? "kein Ziel" : price(p.take_profit, undefined, p.asset_class)}</span>
              </Td>
              <Td className="max-sm:pl-0 max-sm:last:pr-1.5">
                <Menu>
                  <MenuTrigger asChild>
                    <Button variant="ghost" size="icon" aria-label={`Aktionen für ${p.name}`}>
                      <EllipsisVertical />
                    </Button>
                  </MenuTrigger>
                  <MenuContent>
                    <MenuItem onSelect={() => onEdit(p)}>{portfolio.kind === "paper" ? "Stop und Ziel ändern" : "Bearbeiten"}</MenuItem>
                    {portfolio.kind === "paper" ? (
                      <MenuItem onSelect={() => onSell({ instrument: asInstrument(p), side: "sell", quantity: p.quantity, portfolioId: portfolio.id })}>Verkaufen</MenuItem>
                    ) : (
                      <>
                        <MenuItem onSelect={() => onClose(p)}>Verkauf buchen</MenuItem>
                        <MenuItem onSelect={() => onRemove(p)} className="text-down">
                          Eintrag entfernen
                        </MenuItem>
                      </>
                    )}
                  </MenuContent>
                </Menu>
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}

function Allocation({ analytics: a }: { analytics: PortfolioAnalytics }) {
  const money = useMoney();
  const [view, setView] = useState<"chart" | "table">("chart");
  const slices = (items: PortfolioAnalytics["by_class"]) => items.map((s) => ({ key: s.key, label: ASSET_LABEL[s.key] ?? s.key, pct: s.pct, detail: money(s.value, { digits: 0 }) }));
  if (!a.by_class.length) return <Card><Empty title="Das Depot ist leer">Nach der ersten Einzahlung oder Position siehst du hier die Aufteilung.</Empty></Card>;
  return (
    <div className="grid grid-cols-1 gap-4">
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader title="Anlageklassen" />
          <CardBody>
            <ShareBar label="Anlageklassen" parts={slices(a.by_class).map((s) => ({ ...s, color: ASSET_COLOR[s.key] ?? "var(--color-cash)" }))} />
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Sektoren" hint="ohne Bargeld" />
          <CardBody>{a.by_sector.length ? <BarList items={slices(a.by_sector)} /> : <p className="text-muted-foreground">Noch keine Positionen.</p>}</CardBody>
          <CardHeader className="border-t" title="Währungen" hint={`${percent(a.foreign_currency_pct, { digits: 0 })} Fremdwährung`} />
          <CardBody>
            <BarList items={slices(a.by_currency)} />
            <p className="mt-4 text-xs text-muted-foreground">
              Bewertet wird die Handelswährung. Ein weltweiter ETF in EUR enthält zusätzlich indirektes Währungsrisiko.
            </p>
          </CardBody>
        </Card>
      </div>
      <Card>
        <CardHeader title="Rebalancing" hint="Vergleich mit deiner Zielaufteilung" actions={<Segments label="Darstellung" value={view} onChange={setView} options={[["chart", "Diagramm"], ["table", "Tabelle"]]} />} />
        {view === "chart" ? (
          <CardBody>
            <ul className="grid grid-cols-1 gap-4">
              {a.rebalancing.map((r) => {
                const scale = Math.max(...a.rebalancing.flatMap((x) => [x.current_pct, x.target_pct]), 1);
                return (
                  <li key={r.key} className="grid items-center gap-x-4 gap-y-1 sm:grid-cols-[7rem_1fr_16rem]">
                    <span>{ASSET_LABEL[r.key] ?? r.key}</span>
                    <div className="relative h-3 rounded-r bg-raised">
                      <div className="h-full rounded-r" style={{ width: `${(r.current_pct / scale) * 100}%`, background: ASSET_COLOR[r.key] }} />
                      <span className="absolute -inset-y-1 w-0.5 bg-foreground ring-2 ring-card" style={{ left: `calc(${(r.target_pct / scale) * 100}% - 1px)` }} title={`Ziel ${percent(r.target_pct, { digits: 0 })}`} />
                    </div>
                    <span className="num text-sm text-muted-foreground sm:text-right">
                      {percent(r.current_pct, { digits: 1 })} von {percent(r.target_pct, { digits: 0 })}, <b className="font-medium text-foreground">{r.action === "hold" ? "im Rahmen" : `${money(Math.abs(r.amount), { digits: 0 })} ${r.action === "buy" ? "aufstocken" : "reduzieren"}`}</b>
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="mt-4 text-xs text-muted-foreground">Balken: heute. Heller Strich: Ziel. Die Zielwerte änderst du unter Einstellungen.</p>
          </CardBody>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Klasse</Th>
                <Th right>Heute</Th>
                <Th right>Ziel</Th>
                <Th right>Abweichung</Th>
                <Th right>Betrag</Th>
              </tr>
            </thead>
            <tbody>
              {a.rebalancing.map((r) => (
                <tr key={r.key}>
                  <Td>{ASSET_LABEL[r.key] ?? r.key}</Td>
                  <Td right>{percent(r.current_pct, { digits: 1 })}</Td>
                  <Td right>{percent(r.target_pct, { digits: 1 })}</Td>
                  <Td right>{percent(r.drift_pct, { digits: 1, signed: true })}</Td>
                  <Td right>{r.action === "hold" ? "im Rahmen" : money(r.amount, { signed: true, digits: 0 })}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
      {a.is_demo && <DemoNotice>Die Bewertung beruht zumindest teilweise auf Demo-Kursen.</DemoNotice>}
    </div>
  );
}

function RiskTab({ analytics: a }: { analytics: PortfolioAnalytics }) {
  const money = useMoney();
  const r = a.risk;
  return (
    <div className="grid grid-cols-1 gap-4">
      {a.risk_note && <p className="text-sm text-warning">{a.risk_note}</p>}
      {r && (
        <>
          <Card className="p-5 sm:p-6">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-5 md:grid-cols-3 xl:flex xl:justify-between">
              {(
                [
                  ["Volatilität pro Jahr", percent(r.volatility_annual_pct, { digits: 1 }), "Schwankung der Tagesrenditen, hochgerechnet"],
                  ["Value at Risk 95 %", `${money(a.var95_amount)}`, `An 19 von 20 Tagen war der Verlust kleiner (${percent(r.var95_pct)})`],
                  ["Value at Risk 99 %", `${money(a.var99_amount)}`, `An 99 von 100 Tagen war der Verlust kleiner (${percent(r.var99_pct)})`],
                  ["Expected Shortfall 95 %", `${money(a.es95_amount)}`, `Mittlerer Verlust an den schlechtesten 5 % der Tage (${percent(r.es95_pct)})`],
                  ["Größter Rückgang", r.drawdown ? percent(-Math.abs(r.drawdown.max_drawdown_pct), { digits: 1 }) : "–", "Mit heutiger Aufteilung rückwirkend berechnet"],
                  ["Effektive Positionen", number(a.effective_positions, 1), a.largest_position ? `Größte: ${a.largest_position.key} mit ${percent(a.largest_position.pct, { digits: 0 })}` : ""],
                ] as const
              ).map(([label, value, note]) => (
                <div key={label}>
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="num mt-1 text-lg font-semibold">{value}</dd>
                  <dd className="mt-1 text-xs text-muted-foreground">{note}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-4 border-t pt-3 text-xs text-muted-foreground">
              Historische Simulation über {r.observations} gemeinsame Handelstage, Haltedauer ein Tag, inklusive Wechselkursen. Vergangene Schwankungen begrenzen künftige Verluste nicht.
            </p>
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card>
              <CardHeader title="Korrelation" hint="Tagesrenditen" />
              <CardBody>
                {r.correlation_symbols.length > 1 ? (
                  <>
                    <CorrelationMatrix symbols={r.correlation_symbols} matrix={r.correlation} />
                    <p className="mt-3 text-xs text-muted-foreground">Nahe 1 bewegen sich Werte gemeinsam, nahe 0 unabhängig, unter 0 gegenläufig. Hohe Werte bedeuten wenig Streuung.</p>
                  </>
                ) : (
                  <p className="text-muted-foreground">Benötigt mindestens zwei Positionen mit Kurshistorie.</p>
                )}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Rückgänge der heutigen Aufteilung" />
              <CardBody>{r.curve.length > 1 && <DrawdownChart time={r.curve_time} curve={r.curve} className="h-64" />}</CardBody>
            </Card>
          </div>
        </>
      )}
      {a.is_demo && <DemoNotice />}
    </div>
  );
}

// --- Dialoge ---------------------------------------------------------------------

function FormDialog({ title, description, submit, onClose, children, disabled, action }: { title: string; description?: string; submit: string; onClose: () => void; children?: ReactNode; disabled?: boolean; action: { mutate: (v: undefined) => void; isPending: boolean; error: Error | null } & { danger?: boolean } }) {
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    action.mutate(undefined);
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={title} description={description}>
      <form onSubmit={onSubmit} className="flex flex-col gap-4">
        {children}
        {action.error && <ErrorNote error={action.error} />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Abbrechen</Button>
          <Button type="submit" variant={action.danger ? "destructive" : "primary"} disabled={disabled} loading={action.isPending}>
            {submit}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function CreateDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"manual" | "paper">("manual");
  const [cash, setCash] = useState<number | null>(null);
  const [currency, setCurrency] = useState<Currency>("EUR");
  const action = useAction(() => api<PortfolioInfo>("/portfolios", { body: { name, kind, currency, cash: cash ?? 0 } }), {
    quiet: true,
    refresh: REFRESH,
    success: "Depot angelegt",
    onSuccess: (row) => {
      onCreated(row.id);
      onClose();
    },
  });
  return (
    <FormDialog title="Depot anlegen" submit="Depot anlegen" onClose={onClose} action={action} disabled={!name.trim() || (kind === "paper" && !cash)}>
      <Segments label="Art" value={kind} onChange={setKind} options={[["manual", "Eigenes Depot"], ["paper", "Paper-Konto"]]} className="self-start" />
      <p className="-mt-1 text-xs text-muted-foreground">{kind === "manual" ? "Für reale Bestände bei deinem Broker. Käufe und Verkäufe trägst du selbst ein." : "Spielgeldkonto. Positionen entstehen nur über simulierte Orders."}</p>
      <Field label="Name">{(id) => <Input id={id} required maxLength={80} autoFocus value={name} onChange={(e) => setName(e.target.value)} />}</Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Währung" hint="Lässt sich später nicht ändern.">
          {(id, note) => (
            <Select id={id} aria-describedby={note} value={currency} onChange={(e) => setCurrency(e.target.value as Currency)}>
              {CURRENCIES.map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <NumberField label={kind === "paper" ? "Startkapital" : "Bargeld im Depot (optional)"} unit={currency} value={cash} onChange={setCash} />
      </div>
    </FormDialog>
  );
}

function CashDialog({ portfolio, onClose }: { portfolio: PortfolioView; onClose: () => void }) {
  const [direction, setDirection] = useState<"in" | "out">("in");
  const [amount, setAmount] = useState<number | null>(null);
  const action = useAction(() => api(`/portfolios/${portfolio.id}/cash`, { body: { amount: direction === "in" ? amount : -amount! } }), { quiet: true, refresh: REFRESH, success: "Gebucht", onSuccess: onClose });
  return (
    <FormDialog title="Ein- oder auszahlen" description={`Verfügbar: ${money(portfolio.cash, portfolio.base_currency)}`} submit="Buchen" onClose={onClose} action={action} disabled={!amount || amount <= 0}>
      <Segments label="Richtung" value={direction} onChange={setDirection} options={[["in", "Einzahlen"], ["out", "Auszahlen"]]} className="self-start" />
      <NumberField label="Betrag" unit={portfolio.base_currency} value={amount} onChange={setAmount} hint="Ändert die Rendite nicht." />
    </FormDialog>
  );
}

function RenameDialog({ portfolio, onClose }: { portfolio: PortfolioView; onClose: () => void }) {
  const [name, setName] = useState(portfolio.name);
  const action = useAction(() => api(`/portfolios/${portfolio.id}`, { method: "PATCH", body: { name } }), { quiet: true, refresh: REFRESH, success: "Umbenannt", onSuccess: onClose });
  return (
    <FormDialog title="Depot umbenennen" submit="Umbenennen" onClose={onClose} action={action} disabled={!name.trim()}>
      <Field label="Name">{(id) => <Input id={id} required maxLength={80} autoFocus value={name} onChange={(e) => setName(e.target.value)} />}</Field>
    </FormDialog>
  );
}

function DeleteDialog({ portfolio, onClose, onDeleted }: { portfolio: PortfolioView; onClose: () => void; onDeleted: () => void }) {
  const action = useAction(() => api(`/portfolios/${portfolio.id}`, { method: "DELETE" }), {
    quiet: true,
    refresh: [["portfolios"]],
    success: "Depot gelöscht",
    onSuccess: () => {
      onDeleted();
      onClose();
    },
  });
  return (
    <FormDialog title={`„${portfolio.name}“ löschen?`} description="Positionen, Orders und Verlauf dieses Depots werden endgültig entfernt." submit="Endgültig löschen" onClose={onClose} action={{ ...action, danger: true }} />
  );
}

function PositionDialog({ portfolio, onClose }: { portfolio: PortfolioView; onClose: () => void }) {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [units, setUnits] = useState<number | null>(null);
  const [buy, setBuy] = useState<number | null>(null);
  const [stop, setStop] = useState<number | null>(null);
  const [target, setTarget] = useState<number | null>(null);
  const [fromCash, setFromCash] = useState(false);
  const [note, setNote] = useState("");
  const action = useAction(
    () => api(`/portfolios/${portfolio.id}/positions`, { body: { symbol: instrument!.symbol, quantity: units, price: buy, stop_loss: stop, take_profit: target, note: note.trim() || null, pay_from_cash: fromCash } }),
    { quiet: true, refresh: REFRESH, success: "Position erfasst", onSuccess: onClose },
  );
  return (
    <FormDialog title="Position erfassen" description="Für Käufe, die du bereits getätigt hast. Es wird keine Order ausgelöst." submit="Position erfassen" onClose={onClose} action={action} disabled={!instrument || !units || !buy}>
      <SymbolField value={instrument} onChange={setInstrument} />
      <div className="grid gap-4 sm:grid-cols-2">
        <NumberField label="Stück" value={units} onChange={setUnits} />
        <NumberField label="Kaufkurs" unit={instrument?.currency} value={buy} onChange={setBuy} />
        <NumberField label="Stop-Loss (optional)" unit={instrument?.currency} value={stop} onChange={setStop} />
        <NumberField label="Take-Profit (optional)" unit={instrument?.currency} value={target} onChange={setTarget} />
      </div>
      <Field label="Notiz (optional)">{(id) => <Input id={id} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      <label className="flex items-center gap-2.5 text-sm">
        <input type="checkbox" className="size-4 accent-primary" checked={fromCash} onChange={(e) => setFromCash(e.target.checked)} />
        Kaufbetrag vom Bargeld abziehen ({money(portfolio.cash, portfolio.base_currency)})
      </label>
      {instrument && instrument.currency !== portfolio.base_currency && <p className="text-xs text-muted-foreground">Umgerechnet wird mit dem heutigen Wechselkurs {instrument.currency}/{portfolio.base_currency}.</p>}
    </FormDialog>
  );
}

function EditDialog({ portfolio, position: p, onClose }: { portfolio: PortfolioView; position: PositionView; onClose: () => void }) {
  const paper = portfolio.kind === "paper";
  const [units, setUnits] = useState<number | null>(p.quantity);
  const [buy, setBuy] = useState<number | null>(p.avg_price);
  const [stop, setStop] = useState<number | null>(p.stop_loss);
  const [target, setTarget] = useState<number | null>(p.take_profit);
  const [note, setNote] = useState(p.note ?? "");
  const action = useAction(
    () => {
      const body: Record<string, unknown> = {};
      if (!paper && units !== p.quantity) body.quantity = units;
      if (!paper && buy !== p.avg_price) body.avg_price = buy;
      if (stop !== p.stop_loss) body.stop_loss = stop;
      if (target !== p.take_profit) body.take_profit = target;
      if ((note.trim() || null) !== p.note) body.note = note.trim() || null;
      return api(`/portfolios/${portfolio.id}/positions/${p.id}`, { method: "PATCH", body });
    },
    { quiet: true, refresh: REFRESH, success: "Gespeichert", onSuccess: onClose },
  );
  return (
    <FormDialog title={`${p.name} bearbeiten`} description={paper ? "Einen Stop kannst du nachziehen. Lockern geht nur, solange dein Risikolimit eingehalten wird." : undefined} submit="Speichern" onClose={onClose} action={action} disabled={!paper && (!units || !buy)}>
      <div className="grid gap-4 sm:grid-cols-2">
        {!paper && (
          <>
            <NumberField label="Stück" value={units} onChange={setUnits} />
            <NumberField label="Kaufkurs" unit={p.currency} value={buy} onChange={setBuy} />
          </>
        )}
        <NumberField label="Stop-Loss" unit={p.currency} value={stop} onChange={setStop} />
        <NumberField label="Take-Profit" unit={p.currency} value={target} onChange={setTarget} />
      </div>
      <Field label="Notiz">{(id) => <Input id={id} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
    </FormDialog>
  );
}

function CloseDialog({ portfolio, position: p, onClose }: { portfolio: PortfolioView; position: PositionView; onClose: () => void }) {
  const [units, setUnits] = useState<number | null>(p.quantity);
  const [sell, setSell] = useState<number | null>(p.price);
  useEffect(() => setSell((v) => v ?? p.price), [p.price]);
  const action = useAction(() => api(`/portfolios/${portfolio.id}/positions/${p.id}/close`, { body: { quantity: units, price: sell } }), { quiet: true, refresh: REFRESH, success: "Verkauf gebucht", onSuccess: onClose });
  return (
    <FormDialog title={`Verkauf von ${p.name} buchen`} description="Hält einen bereits getätigten Verkauf fest. Der Erlös wird dem Bargeld gutgeschrieben." submit="Verkauf buchen" onClose={onClose} action={action} disabled={!units || !sell}>
      <div className="grid gap-4 sm:grid-cols-2">
        <NumberField label="Stück" value={units} onChange={setUnits} hint={`Bestand: ${quantity(p.quantity)}`} />
        <NumberField label="Verkaufskurs" unit={p.currency} value={sell} onChange={setSell} />
      </div>
    </FormDialog>
  );
}

function RemoveDialog({ portfolio, position: p, onClose }: { portfolio: PortfolioView; position: PositionView; onClose: () => void }) {
  const action = useAction(() => api(`/portfolios/${portfolio.id}/positions/${p.id}`, { method: "DELETE" }), { quiet: true, refresh: REFRESH, success: "Eintrag entfernt", onSuccess: onClose });
  return <FormDialog title={`Eintrag „${p.name}“ entfernen?`} description="Für irrtümlich erfasste Positionen. Es wird kein Verkauf und kein Gewinn gebucht." submit="Entfernen" onClose={onClose} action={{ ...action, danger: true }} />;
}
