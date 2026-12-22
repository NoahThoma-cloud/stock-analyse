"use client";

import {
  Bell, BellRing, BrainCircuit, Briefcase, CandlestickChart, Globe, LayoutDashboard, ListOrdered, LogOut, Menu as MenuIcon, Radar, Search, Settings, ShieldCheck,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import { useConnection } from "@/lib/live";
import { useAction, useAuth, useNotifications, useStatus } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Logo } from "./logo";
import { chartHref, TimeAgo } from "./market";
import { SearchDialog } from "./symbol-search";
import { Button } from "./ui/button";
import { Badge, Empty } from "./ui/misc";
import { Drawer, Popover, Tip } from "./ui/overlays";

const NAV = [
  ["/", "Dashboard", LayoutDashboard],
  ["/maerkte", "Märkte", Globe],
  ["/chart", "Chart", CandlestickChart],
  ["/scanner", "Scanner", Radar],
  ["/analyst", "KI-Analyst", BrainCircuit],
  ["/portfolio", "Portfolio", Briefcase],
  ["/risiko", "Risiko", ShieldCheck],
  ["/orders", "Paper-Trading", ListOrdered],
  ["/alarme", "Alarme", BellRing],
  ["/einstellungen", "Einstellungen", Settings],
] as const;

function Navigation({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();
  const router = useRouter();
  const auth = useAuth();
  const logout = useAction(() => api("/auth/logout", { method: "POST" }), {
    onSuccess: () => {
      router.replace("/login");
      setTimeout(() => location.reload(), 50);
    },
  });
  return (
    <div className="flex h-full flex-col">
      <Link href="/" onClick={onNavigate} className="px-5 pt-5 pb-6">
        <Logo />
      </Link>
      <nav aria-label="Hauptnavigation" className="scroll-thin flex flex-1 flex-col gap-0.5 overflow-y-auto px-3">
        {NAV.map(([href, label, Icon]) => {
          const active = path === href;
          return (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn("flex items-center gap-3 rounded-md px-3 py-2 text-sm", active ? "bg-raised font-medium text-foreground" : "text-muted-foreground hover:bg-raised/60 hover:text-foreground")}
            >
              <Icon className={cn("size-4", active && "text-primary")} aria-hidden />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="flex items-center justify-between gap-2 border-t px-5 py-3">
        <span className="truncate text-xs text-muted-foreground" title={auth.data?.email ?? undefined}>
          {auth.data?.email}
        </span>
        <Button variant="ghost" size="icon" aria-label="Abmelden" title="Abmelden" loading={logout.isPending} onClick={() => logout.mutate(undefined)}>
          {!logout.isPending && <LogOut />}
        </Button>
      </div>
    </div>
  );
}

function ConnectionStatus() {
  const connection = useConnection();
  const status = useStatus();
  const mode = status.data?.active;
  const [text, dot] = connection === "open" ? ["Verbunden", "bg-up"] : connection === "connecting" ? ["Verbindet …", "bg-warning"] : ["Getrennt", "bg-down"];
  return (
    <div className="flex items-center gap-2">
      {mode && mode !== "live" && (
        <Tip content={mode === "demo" ? "Alle Kurse sind künstlich erzeugt. Reale Daten aktivierst du in den Einstellungen." : "Einige Werte haben keinen Datenanbieter und zeigen Demo-Kurse. Sie sind einzeln gekennzeichnet."}>
          <Badge tone="info" tabIndex={0}>
            {mode === "demo" ? "Demo-Daten" : "Teilweise Demo"}
          </Badge>
        </Tip>
      )}
      <Tip
        content={
          connection === "open" ? (status.data && !status.data.worker_alive ? "Verbindung steht, aber der Hintergrunddienst läuft nicht. Kurse und Alarme pausieren." : "Kurse, Signale und Alarme treffen laufend ein.") : "Die Live-Verbindung wird automatisch wieder aufgebaut."
        }
      >
        <span tabIndex={0} role="status" className="flex items-center gap-2 rounded text-xs text-muted-foreground">
          <span className={cn("size-2 rounded-full", status.data && !status.data.worker_alive && connection === "open" ? "bg-warning" : dot)} aria-hidden />
          <span className="max-sm:sr-only">{text}</span>
        </span>
      </Tip>
    </div>
  );
}

function NotificationBell() {
  const list = useNotifications();
  const read = useAction(() => api("/notifications/read", { method: "POST" }), { refresh: [["notifications"]] });
  const unread = list.data?.unread ?? 0;
  return (
    <Popover
      trigger={
        <button type="button" className="relative rounded-md p-2 text-muted-foreground hover:bg-raised hover:text-foreground" aria-label={unread ? `Benachrichtigungen, ${unread} ungelesen` : "Benachrichtigungen"}>
          <Bell className="size-4.5" />
          {unread > 0 && <span className="num absolute top-0.5 right-0.5 min-w-4 rounded-full bg-primary px-1 text-center text-[10px] leading-4 font-semibold text-primary-foreground">{unread > 99 ? "99+" : unread}</span>}
        </button>
      }
    >
      <div className="sticky top-0 flex items-center justify-between border-b bg-card px-4 py-2.5">
        <h2 className="font-semibold">Benachrichtigungen</h2>
        <Button size="sm" variant="ghost" disabled={!unread || read.isPending} onClick={() => read.mutate(undefined)}>
          Alle gelesen
        </Button>
      </div>
      {list.data?.items.length ? (
        <ul>
          {list.data.items.map((item) => (
            <li key={item.id} className="border-b px-4 py-3 last:border-0">
              <div className="flex items-baseline justify-between gap-3">
                {item.symbol ? (
                  <Link href={chartHref(item.symbol)} className={cn("hover:text-primary", !item.read_at && "font-medium")}>
                    {item.title}
                  </Link>
                ) : (
                  <span className={cn(!item.read_at && "font-medium")}>{item.title}</span>
                )}
                <span className="shrink-0 text-2xs text-muted-foreground" title={when(item.created_at)}>
                  <TimeAgo value={item.created_at} />
                </span>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground">{item.body}</p>
            </li>
          ))}
        </ul>
      ) : (
        <Empty icon={Bell} title="Noch keine Benachrichtigungen">
          Ausgelöste Alarme, ausgeführte Orders und fertige Analysen erscheinen hier.
        </Empty>
      )}
    </Popover>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [menu, setMenu] = useState(false);
  const [search, setSearch] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
      if ((e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        setSearch(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="min-h-dvh lg:pl-56">
      <a href="#inhalt" className="sr-only z-50 rounded bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Zum Inhalt springen
      </a>
      <aside className="fixed inset-y-0 left-0 hidden w-56 border-r bg-card lg:block">
        <Navigation />
      </aside>
      <Drawer open={menu} onOpenChange={setMenu} title="Navigation">
        <Navigation onNavigate={() => setMenu(false)} />
      </Drawer>
      <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b bg-background/95 px-4 lg:px-6">
        <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Menü öffnen" onClick={() => setMenu(true)}>
          <MenuIcon />
        </Button>
        <button
          type="button"
          onClick={() => setSearch(true)}
          className="flex h-9 min-w-0 flex-1 items-center gap-2.5 rounded-md border bg-card px-3 text-sm text-muted-foreground hover:border-line hover:text-foreground sm:max-w-80"
        >
          <Search className="size-4 shrink-0" aria-hidden />
          <span className="truncate">Aktie, ETF, Krypto, Währung</span>
          <kbd className="ml-auto rounded border border-line px-1.5 font-sans text-2xs max-sm:hidden">Strg K</kbd>
        </button>
        <div className="ml-auto flex items-center gap-3">
          <ConnectionStatus />
          <NotificationBell />
        </div>
      </header>
      <main id="inhalt" className="mx-auto max-w-[1760px] px-4 py-5 lg:px-6">
        {children}
      </main>
      <SearchDialog
        open={search}
        onOpenChange={setSearch}
        onPick={(item) => {
          setSearch(false);
          router.push(chartHref(item.symbol));
        }}
      />
    </div>
  );
}
