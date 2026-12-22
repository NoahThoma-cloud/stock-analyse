"use client";

import { Bell, BellRing, Trash2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useEffect, useState } from "react";
import { SymbolLink, TimeAgo } from "@/components/market";
import { SymbolField } from "@/components/symbol-search";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, NumberField, Select } from "@/components/ui/field";
import { Badge, Empty, ErrorNote, Load, PageHeader } from "@/components/ui/misc";
import { Switch } from "@/components/ui/overlays";
import { api } from "@/lib/api";
import type { AlertInput, AlertOut, Instrument } from "@/lib/api-types";
import { number, percent, price, TF_LONG } from "@/lib/format";
import { useAction, useAlerts, useInstrument, useMarkets, useNotifications } from "@/lib/queries";

const KINDS: Record<AlertInput["kind"], string> = {
  price_above: "Kurs steigt über",
  price_below: "Kurs fällt unter",
  change_pct: "Tagesbewegung ab",
  signal: "Scanner-Signal ab Qualität",
};

export default function AlertsPage() {
  return (
    <Suspense>
      <Alerts />
    </Suspense>
  );
}

function Alerts() {
  const alerts = useAlerts();
  const notifications = useNotifications();
  const markets = useMarkets();
  const toggle = useAction(({ id, active }: { id: string; active: boolean }) => api(`/alerts/${id}`, { method: "PATCH", body: { active } }), { refresh: [["alerts"]] });
  const remove = useAction((id: string) => api(`/alerts/${id}`, { method: "DELETE" }), { refresh: [["alerts"]], success: "Alarm gelöscht" });
  const find = (symbol: string | null) => markets.data?.find((m) => m.instrument.symbol === symbol)?.instrument;
  const text = (a: AlertOut) => {
    const inst = find(a.symbol);
    const value = a.kind === "change_pct" ? `± ${percent(a.threshold, { digits: 1 })}` : a.kind === "signal" ? number(a.threshold, 0) : price(a.threshold, inst?.currency, inst?.asset_class);
    return `${KINDS[a.kind]} ${value}${a.timeframe ? `, ${TF_LONG[a.timeframe]}` : ""}`;
  };
  return (
    <>
      <PageHeader title="Alarme" description="Atlas prüft Kursalarme laufend, solange der Markt geöffnet ist." />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[22rem_minmax(0,1fr)]">
        <div className="grid content-start grid-cols-1 gap-4">
          <NewAlert />
          <BrowserNotifications />
        </div>
        <div className="grid content-start grid-cols-1 gap-4">
          <Card>
            <CardHeader title="Aktive Regeln" hint={alerts.data ? `${alerts.data.filter((a) => a.active).length} von ${alerts.data.length} eingeschaltet` : undefined} />
            <Load query={alerts} rows={4}>
              {(rows) =>
                rows.length ? (
                  <ul className="divide-y border-t">
                    {rows.map((a) => (
                      <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5 sm:px-6">
                        <Switch label={`Alarm ${text(a)}`} checked={a.active} disabled={toggle.isPending} onCheckedChange={(active) => toggle.mutate({ id: a.id, active })} />
                        <div className="min-w-40 flex-1">
                          {a.symbol ? <SymbolLink symbol={a.symbol} name={find(a.symbol)?.name ?? a.symbol} /> : <span className="font-medium">Gesamte Watchlist</span>}
                        </div>
                        <span className="num min-w-48 flex-1">{text(a)}</span>
                        <span className="text-xs text-muted-foreground">
                          {a.last_triggered_at ? (
                            <>
                              Ausgelöst <TimeAgo value={a.last_triggered_at} />
                            </>
                          ) : (
                            "Noch nicht ausgelöst"
                          )}
                        </span>
                        <Badge>{a.repeat ? "Wiederholt" : "Einmalig"}</Badge>
                        <Button variant="ghost" size="icon" aria-label="Alarm löschen" title="Alarm löschen" disabled={remove.isPending} onClick={() => remove.mutate(a.id)}>
                          <Trash2 />
                        </Button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty icon={BellRing} title="Noch keine Alarme">
                    Lege fest, wann Atlas dich benachrichtigen soll.
                  </Empty>
                )
              }
            </Load>
          </Card>
          <Card>
            <CardHeader title="Letzte Benachrichtigungen" />
            <Load query={notifications} rows={3}>
              {(list) =>
                list.items.length ? (
                  <ul className="scroll-thin max-h-96 divide-y overflow-y-auto border-t">
                    {list.items.map((n) => (
                      <li key={n.id} className="px-5 py-3.5 sm:px-6">
                        <p className="flex items-baseline justify-between gap-4">
                          <span className="font-medium">{n.title}</span>
                          <span className="shrink-0 text-xs text-muted-foreground">
                            <TimeAgo value={n.created_at} />
                          </span>
                        </p>
                        <p className="mt-0.5 text-sm text-muted-foreground">{n.body}</p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty icon={Bell} title="Noch keine Benachrichtigungen" />
                )
              }
            </Load>
          </Card>
        </div>
      </div>
    </>
  );
}

function NewAlert() {
  const params = useSearchParams();
  const preset = useInstrument(params.get("symbol") ?? "");
  const [kind, setKind] = useState<AlertInput["kind"]>("price_above");
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [threshold, setThreshold] = useState<number | null>(null);
  const [timeframe, setTimeframe] = useState("");
  const [repeat, setRepeat] = useState(false);
  const loaded = preset.data?.instrument;
  useEffect(() => {
    if (loaded) setInstrument(loaded);
  }, [loaded]);
  const current = useInstrument(instrument?.symbol ?? "").data?.quote;
  const create = useAction((body: unknown) => api<AlertOut>("/alerts", { body }), { quiet: true, refresh: [["alerts"]], success: "Alarm angelegt", onSuccess: () => setThreshold(null) });
  const signal = kind === "signal";
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate({ kind, symbol: instrument?.symbol ?? null, threshold, timeframe: signal && timeframe ? timeframe : null, repeat });
  };
  const already = current && threshold && ((kind === "price_above" && current.price >= threshold) || (kind === "price_below" && current.price <= threshold));
  return (
    <Card>
      <CardHeader title="Neuer Alarm" />
      <CardBody>
        <form onSubmit={onSubmit} className="flex flex-col gap-4">
          <Field label="Auslöser">
            {(id) => (
              <Select
                id={id}
                value={kind}
                onChange={(e) => {
                  setKind(e.target.value as AlertInput["kind"]);
                  setThreshold(e.target.value === "signal" ? 60 : null);
                }}
              >
                {Object.entries(KINDS).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <SymbolField label={signal ? "Instrument (leer: ganze Watchlist)" : "Instrument"} value={instrument} onChange={setInstrument} />
          <NumberField
            label={signal ? "Mindestqualität" : kind === "change_pct" ? "Bewegung" : "Kursmarke"}
            unit={signal ? "/ 100" : kind === "change_pct" ? "%" : instrument?.currency}
            value={threshold}
            onChange={setThreshold}
            hint={already ? "Der Kurs liegt bereits jenseits dieser Marke, der Alarm löst sofort aus." : current && !signal ? `Aktuell ${price(current.price, current.currency, instrument?.asset_class)}` : undefined}
          />
          {signal ? (
            <Field label="Zeiteinheit">
              {(id) => (
                <Select id={id} value={timeframe} onChange={(e) => setTimeframe(e.target.value)}>
                  <option value="">Alle</option>
                  {["1h", "4h", "1d"].map((tf) => (
                    <option key={tf} value={tf}>
                      {TF_LONG[tf]}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          ) : (
            <label className="flex items-center gap-2.5 text-sm">
              <input type="checkbox" className="size-4 accent-primary" checked={repeat} onChange={(e) => setRepeat(e.target.checked)} />
              Nach dem Auslösen aktiv lassen
            </label>
          )}
          {create.error && <ErrorNote error={create.error} />}
          <Button type="submit" variant="primary" loading={create.isPending} disabled={threshold === null || (!signal && !instrument)}>
            Alarm anlegen
          </Button>
        </form>
      </CardBody>
    </Card>
  );
}

function BrowserNotifications() {
  const [permission, setPermission] = useState<NotificationPermission | "unsupported" | null>(null);
  useEffect(() => setPermission("Notification" in window ? Notification.permission : "unsupported"), []);
  if (permission === null) return null;
  return (
    <Card>
      <CardHeader title="Browser-Meldungen" />
      <CardBody className="flex flex-col items-start gap-3">
        <p className="text-muted-foreground">
          {permission === "granted"
            ? "Eingeschaltet. Du siehst Meldungen auch, wenn Atlas in einem anderen Tab läuft."
            : permission === "denied"
              ? "Im Browser blockiert. Du kannst sie in den Website-Einstellungen des Browsers erlauben."
              : permission === "unsupported"
                ? "Dieser Browser unterstützt keine Meldungen."
                : "Zeigt Alarme auch an, wenn Atlas in einem anderen Tab läuft."}
        </p>
        {permission === "default" && (
          <Button size="sm" onClick={() => void Notification.requestPermission().then(setPermission)}>
            Einschalten
          </Button>
        )}
      </CardBody>
    </Card>
  );
}
