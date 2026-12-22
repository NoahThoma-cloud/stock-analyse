"use client";

import { CircleCheck, CircleDashed, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { DemoNotice } from "@/components/market";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field, Input, NumberField } from "@/components/ui/field";
import { ErrorNote, Load, PageHeader } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { RiskSettingsBody, SystemStatus } from "@/lib/api-types";
import { ASSET_LABEL, number, percent, when } from "@/lib/format";
import { useAction, useRiskSettings, useStatus } from "@/lib/queries";

const MODE = {
  live: "Es werden ausschließlich reale Daten verwendet.",
  mixed: "Werte ohne passenden Datenanbieter zeigen gekennzeichnete Demo-Kurse.",
  demo: "Alle Kurse sind künstlich erzeugt.",
} as const;
const SETUP: [string, string, string][] = [
  ["Twelve Data, kostenlos", "TWELVEDATA_API_KEY", "Kurse im Tagesverlauf für US-Aktien, US-ETFs und Devisen. Xetra und Schweizer Börse sind nur im bezahlten Tarif enthalten."],
  ["Alpha Vantage, kostenlos", "ALPHAVANTAGE_API_KEY", "Schlusskurse für Xetra-Werte und bestätigte Termine für Quartalszahlen, 25 Abrufe pro Tag."],
  ["Financial Modeling Prep, kostenloser Einstieg", "FMP_API_KEY", "Weitere Kennzahlen. Nicht nötig, die Bilanzzahlen von US-Firmen kommen ohne Schlüssel von der Börsenaufsicht."],
  ["Anthropic, kostet pro Bericht", "ANTHROPIC_API_KEY", "KI-Analyst mit Claude. Ohne Schlüssel schreibt Atlas die Berichte nach festen Regeln."],
];

export default function SettingsPage() {
  const status = useStatus();
  const settings = useRiskSettings();
  return (
    <>
      <PageHeader title="Einstellungen" />
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader title="Risikolimits" hint="gelten für jede Paper-Order" />
          <CardBody>
            <Load query={settings} rows={6}>
              {(data) => <RiskForm initial={data} />}
            </Load>
          </CardBody>
        </Card>
        <div className="grid content-start grid-cols-1 gap-4">
          <Card>
            <CardHeader title="Datenquellen" />
            <CardBody>
              <Load query={status} rows={5}>
                {(s) => <Sources status={s} />}
              </Load>
            </CardBody>
          </Card>
          <Password />
        </div>
      </div>
    </>
  );
}

const Row = ({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) => (
  <li className="flex items-start gap-3 py-2.5">
    <span className="mt-0.5">{icon}</span>
    <span className="min-w-0">
      <span className="block font-medium">{title}</span>
      <span className="block text-xs text-muted-foreground">{children}</span>
    </span>
  </li>
);

function Sources({ status: s }: { status: SystemStatus }) {
  const ok = <CircleCheck className="size-4 text-up" aria-label="Aktiv" />;
  const idle = <CircleDashed className="size-4 text-muted-foreground" aria-label="Bereit" />;
  const bad = <TriangleAlert className="size-4 text-warning" aria-label="Problem" />;
  return (
    <>
      <p>{MODE[s.active]}</p>
      <ul className="mt-3 divide-y border-y">
        {s.providers.map((p) => (
          <Row key={p.name} title={p.label} icon={p.error ? bad : p.used ? ok : idle}>
            {p.error ?? (p.used ? "Letzter Abruf erfolgreich" : "Bereit, noch nicht abgefragt")}
          </Row>
        ))}
        <Row title="KI-Analyst (Claude)" icon={s.ai_enabled ? ok : idle}>
          {s.ai_enabled ? (s.ai_model ? `Modell ${s.ai_model}` : "Neuestes verfügbares Opus-Modell wird automatisch gewählt") : "Kein Schlüssel hinterlegt"}
        </Row>
        <Row title="Hintergrunddienst" icon={s.worker_alive ? ok : bad}>
          {s.worker_alive ? (s.scanner ? `Letzter Scan ${when(s.scanner.at)}, ${number(s.scanner.symbols, 0)} Werte` : "Läuft, erster Scan steht noch aus") : "Läuft nicht. Kurse, Alarme und Scanner pausieren."}
        </Row>
      </ul>
      <details className="mt-4">
        <summary className="text-sm font-medium">Weitere Quellen einrichten</summary>
        <div className="mt-3 flex flex-col gap-3 text-sm">
          <p className="text-muted-foreground">
            Trage den Schlüssel auf dem Server in die Datei <code className="rounded bg-raised px-1">.env</code> ein und starte Atlas neu. Schlüssel werden nie an den Browser übertragen.
          </p>
          <dl className="grid gap-3">
            {SETUP.map(([name, variable, text]) => (
              <div key={variable}>
                <dt>
                  {name} <code className="ml-1 rounded bg-raised px-1 text-xs">{variable}</code>
                </dt>
                <dd className="text-xs text-muted-foreground">{text}</dd>
              </div>
            ))}
          </dl>
        </div>
      </details>
      {s.active === "demo" && s.data_mode === "demo" && (
        <div className="mt-4">
          <DemoNotice>
            Der Demo-Modus ist fest eingestellt. Mit <code>DATA_MODE=auto</code> nutzt Atlas reale Quellen, wo sie verfügbar sind.
          </DemoNotice>
        </div>
      )}
    </>
  );
}

const LIMITS = [
  ["risk_per_trade_pct", "Standardrisiko pro Trade", "Empfohlen 0,5 bis 1 %"],
  ["max_risk_per_trade_pct", "Höchstrisiko pro Trade", "Obergrenze 2 %"],
  ["max_open_risk_pct", "Offenes Risiko gesamt", "Summe aller Verluste bis zu den Stops"],
  ["max_position_pct", "Größte Einzelposition", "Anteil am Depot"],
  ["max_crypto_pct", "Krypto-Anteil", "Anteil am Depot"],
  ["daily_loss_limit_pct", "Tagesverlust-Grenze", "Danach keine neuen Käufe an diesem Tag"],
] as const;
const CLASSES = ["stock", "etf", "crypto", "forex", "cash"] as const;

function RiskForm({ initial }: { initial: RiskSettingsBody }) {
  const [form, setForm] = useState<{ [K in keyof RiskSettingsBody]: RiskSettingsBody[K] | null }>(initial);
  const [targets, setTargets] = useState<Record<string, number | null>>(initial.target_allocation as Record<string, number>);
  useEffect(() => {
    setForm(initial);
    setTargets(initial.target_allocation as Record<string, number>);
  }, [initial]);
  const total = CLASSES.reduce((sum, key) => sum + (targets[key] ?? 0), 0);
  const save = useAction(
    () => api<RiskSettingsBody>("/risk/settings", { method: "PUT", body: { ...form, target_allocation: Object.fromEntries(CLASSES.map((k) => [k, targets[k] ?? 0])) } }),
    { quiet: true, refresh: [["risk-settings"], ["portfolio"]], success: "Einstellungen gespeichert" },
  );
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(undefined);
  };
  const complete = LIMITS.every(([key]) => form[key] !== null) && form.min_risk_reward !== null;
  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-5">
      <div className="grid gap-4 sm:grid-cols-2">
        {LIMITS.map(([key, label, hint]) => (
          <NumberField key={key} label={label} hint={hint} unit="%" value={form[key]} onChange={(v) => setForm({ ...form, [key]: v })} />
        ))}
        <NumberField label="Mindest-Chance/Risiko" hint="Darunter erscheint ein Hinweis" unit=": 1" value={form.min_risk_reward} onChange={(v) => setForm({ ...form, min_risk_reward: v })} />
      </div>
      <fieldset className="border-t pt-4">
        <legend className="sr-only">Zielaufteilung</legend>
        <p className="mb-3 flex items-baseline justify-between text-sm">
          <span className="font-medium">Zielaufteilung für Rebalancing</span>
          <span className={Math.abs(total - 100) > 0.01 ? "num text-warning" : "num text-muted-foreground"}>Summe {percent(total, { digits: 0 })}</span>
        </p>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          {CLASSES.map((key) => (
            <NumberField key={key} label={ASSET_LABEL[key]} unit="%" value={targets[key] ?? 0} onChange={(v) => setTargets({ ...targets, [key]: v })} />
          ))}
        </div>
      </fieldset>
      {save.error && <ErrorNote error={save.error} />}
      <Button type="submit" variant="primary" className="self-start" loading={save.isPending} disabled={!complete || Math.abs(total - 100) > 0.01}>
        Einstellungen speichern
      </Button>
    </form>
  );
}

function Password() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const change = useAction(() => api("/auth/password", { body: { current, new: next } }), {
    quiet: true,
    success: "Passwort geändert. Andere Sitzungen wurden beendet.",
    onSuccess: () => {
      setCurrent("");
      setNext("");
    },
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    change.mutate(undefined);
  };
  return (
    <Card>
      <CardHeader title="Passwort ändern" />
      <CardBody>
        <form onSubmit={onSubmit} className="grid gap-4 sm:grid-cols-2">
          <Field label="Aktuelles Passwort">{(id) => <Input id={id} type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />}</Field>
          <Field label="Neues Passwort" hint="Mindestens 10 Zeichen">
            {(id, note) => <Input id={id} aria-describedby={note} type="password" autoComplete="new-password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />}
          </Field>
          {change.error && <ErrorNote error={change.error} className="sm:col-span-2" />}
          <Button type="submit" className="justify-self-start" loading={change.isPending}>
            Passwort ändern
          </Button>
        </form>
      </CardBody>
    </Card>
  );
}
