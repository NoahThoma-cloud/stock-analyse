"use client";

import { ListOrdered } from "lucide-react";
import { useState } from "react";
import { Delta, QualityBadge, SymbolLink } from "@/components/market";
import { OrderTicket } from "@/components/order-ticket";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Badge, Empty, Load, PageHeader, Table, Td, Th, type Tone } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { OrderOut } from "@/lib/api-types";
import { money, number, percent, price, quantity, when } from "@/lib/format";
import { useAction, useMarkets, useOrders, usePortfolios, useStatus } from "@/lib/queries";

const STATUS: Record<OrderOut["status"], [string, Tone]> = {
  pending_confirmation: ["Unbestätigt", "warning"],
  open: ["Offen", "info"],
  filled: ["Ausgeführt", "up"],
  cancelled: ["Storniert", "neutral"],
  rejected: ["Abgelehnt", "down"],
  expired: ["Abgelaufen", "neutral"],
};
const TYPE = { market: "Market", limit: "Limit", stop: "Stop" } as const;

export default function OrdersPage() {
  const orders = useOrders();
  const markets = useMarkets();
  const status = useStatus();
  const portfolios = usePortfolios();
  const [ticket, setTicket] = useState(false);
  const cancel = useAction((id: string) => api(`/orders/${id}/cancel`, { method: "POST" }), { refresh: [["orders"]], success: "Order storniert" });
  const find = (symbol: string) => markets.data?.find((m) => m.instrument.symbol === symbol)?.instrument;
  const open = orders.data?.filter((o) => o.status === "open") ?? [];
  const done = orders.data?.filter((o) => o.status !== "open") ?? [];
  const closed = done.filter((o) => o.status === "filled" && o.realized_pnl !== null);
  const wins = closed.filter((o) => (o.realized_pnl ?? 0) > 0).length;

  const table = (rows: OrderOut[], cancellable: boolean) => (
    <Table>
      <thead>
        <tr>
          <Th>Zeit</Th>
          <Th>Wert</Th>
          <Th>Order</Th>
          <Th right>Stück</Th>
          <Th right>Kurs</Th>
          <Th right className="max-md:hidden">Stop / Ziel</Th>
          <Th right>{cancellable ? "" : "Ergebnis"}</Th>
          <Th>Status</Th>
        </tr>
      </thead>
      <tbody>
        {rows.map((o) => {
          const inst = find(o.symbol);
          const [label, tone] = STATUS[o.status];
          const currency = portfolios.data?.find((p) => p.id === o.portfolio_id)?.currency;
          return (
            <tr key={o.id} className="align-top hover:bg-raised/40">
              <Td className="num text-muted-foreground">{when(o.filled_at ?? o.created_at, "dateTime")}</Td>
              <Td className="max-w-52">
                <SymbolLink symbol={o.symbol} name={inst?.name ?? o.symbol} />
              </Td>
              <Td>
                {o.side === "buy" ? "Kauf" : "Verkauf"} <span className="text-muted-foreground">{TYPE[o.type]}</span>
              </Td>
              <Td right>{quantity(o.quantity)}</Td>
              <Td right>{price(o.fill_price ?? o.limit_price, inst?.currency, inst?.asset_class)}</Td>
              <Td right className="text-muted-foreground max-md:hidden">
                {o.stop_loss === null ? "–" : price(o.stop_loss, undefined, inst?.asset_class)} / {o.take_profit === null ? "–" : price(o.take_profit, undefined, inst?.asset_class)}
              </Td>
              <Td right>
                {cancellable ? (
                  <Button size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate(o.id)}>
                    Stornieren
                  </Button>
                ) : (
                  <>
                    {o.realized_pnl !== null ? <Delta amount={o.realized_pnl} currency={currency} /> : "–"}
                    {o.fee !== null && <span className="block text-xs text-muted-foreground">Gebühr {money(o.fee, currency)}</span>}
                  </>
                )}
              </Td>
              <Td className="max-w-72">
                <span className="flex items-center gap-1.5">
                  <Badge tone={tone}>{label}</Badge>
                  {o.data_quality && <QualityBadge data={{ quality: o.data_quality }} short />}
                </span>
                {o.reason && <span className="mt-1 block text-xs whitespace-normal text-muted-foreground">{o.reason}</span>}
              </Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
  return (
    <>
      <PageHeader
        title="Paper-Trading"
        description={`Simulierter Handel mit Spielgeld. Jede Order bestätigst du einzeln.${status.data ? ` Angenommen werden ${percent(status.data.paper_fee_pct)} Gebühr und ${percent(status.data.paper_slippage_pct)} Kursabweichung.` : ""}`}
      >
        <Button variant="primary" onClick={() => setTicket(true)}>
          Neue Paper-Order
        </Button>
      </PageHeader>
      <div className="grid grid-cols-1 gap-4">
        {open.length > 0 && (
          <Card>
            <CardHeader title="Offene Orders" hint="werden nur bei geöffnetem Markt ausgeführt" />
            {table(open, true)}
          </Card>
        )}
        <Card>
          <CardHeader title="Orderbuch" hint={closed.length ? `${closed.length} abgeschlossene Trades, ${percent((wins / closed.length) * 100, { digits: 0 })} im Plus, Summe ${number(closed.reduce((a, o) => a + (o.realized_pnl ?? 0), 0), 2, 2)} EUR` : undefined} />
          <Load query={orders} rows={6}>
            {() =>
              done.length ? (
                table(done, false)
              ) : (
                <Empty icon={ListOrdered} title="Noch keine ausgeführten Orders">
                  Teste eine Handelsidee, ohne echtes Geld einzusetzen.
                </Empty>
              )
            }
          </Load>
        </Card>
        <p className="text-xs text-muted-foreground">Echter Handel ist nicht angebunden. Atlas kann derzeit keine Order an einen Broker senden.</p>
      </div>
      <OrderTicket open={ticket} onOpenChange={setTicket} draft={{}} />
    </>
  );
}
