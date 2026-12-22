"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { Field, Input, NumberField, Select } from "@/components/ui/field";
import { ErrorNote, Loading } from "@/components/ui/misc";
import { api } from "@/lib/api";
import type { AuthStatus } from "@/lib/api-types";
import { CURRENCIES, type Currency } from "@/lib/currency";
import { useAction, useAuth } from "@/lib/queries";

export default function LoginPage() {
  const router = useRouter();
  const client = useQueryClient();
  const auth = useAuth();
  const [register, setRegister] = useState<boolean | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [capital, setCapital] = useState<number | null>(5000);
  const [currency, setCurrency] = useState<Currency>("EUR");
  const setup = auth.data?.setup_required ?? false;
  const creating = register ?? setup;
  const submit = useAction(
    () => api<AuthStatus>(creating ? "/auth/register" : "/auth/login", { body: creating ? { email, password, starting_capital: capital, currency } : { email, password } }),
    { quiet: true, onSuccess: (status) => client.setQueryData(["auth"], status) },
  );
  const signedIn = auth.data?.authenticated;
  useEffect(() => {
    if (signedIn) router.replace("/");
  }, [signedIn, router]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    submit.mutate(undefined);
  };
  return (
    <main className="page min-h-dvh pt-6 pb-16">
      <Logo size="large" className="h-10 sm:h-12" />
      <div className="mt-[12vh] w-full max-w-sm">
        {auth.error && !auth.data ? (
          <ErrorNote error={auth.error} retry={() => void auth.refetch()} />
        ) : !auth.data || signedIn ? (
          <Loading rows={3} />
        ) : (
          <form onSubmit={onSubmit} className="flex flex-col gap-4">
            <div className="mb-4">
              <h1 className="title-2">{creating ? "Konto einrichten" : "Anmelden"}</h1>
              {setup && <p className="mt-3 text-base text-muted-foreground">Das erste Konto auf diesem Server. Danach ist die Registrierung geschlossen.</p>}
            </div>
            <Field label="E-Mail">{(id) => <Input id={id} type="email" autoComplete="username" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
            <Field label="Passwort" hint={creating ? "Mindestens 10 Zeichen" : undefined}>
              {(id, note) => (
                <Input id={id} aria-describedby={note} type="password" autoComplete={creating ? "new-password" : "current-password"} required minLength={creating ? 10 : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
              )}
            </Field>
            {creating && (
              <>
                <Field label="Währung deiner Depots">
                  {(id) => (
                    <Select id={id} value={currency} onChange={(e) => setCurrency(e.target.value as Currency)}>
                      {CURRENCIES.map(([code, label]) => (
                        <option key={code} value={code}>
                          {label}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <NumberField label="Startkapital im Paper-Konto" unit={currency} value={capital} onChange={setCapital} hint="Spielgeld für simulierte Trades, zwischen 100 und 1.000.000" />
              </>
            )}
            {submit.error && <ErrorNote error={submit.error} />}
            <Button type="submit" variant="primary" size="lg" loading={submit.isPending} disabled={creating && !capital}>
              {creating ? "Konto einrichten" : "Anmelden"}
            </Button>
            {!setup && auth.data.registration_open && (
              <Button variant="ghost" onClick={() => setRegister(!creating)}>
                {creating ? "Ich habe schon ein Konto" : "Neues Konto anlegen"}
              </Button>
            )}
          </form>
        )}
      </div>
    </main>
  );
}
