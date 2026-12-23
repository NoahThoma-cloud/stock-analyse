"use client";

import { Bell, BellRing, BrainCircuit, Briefcase, CandlestickChart, Ellipsis, Globe, House, ListOrdered, LogOut, Newspaper, Radar, Search, Settings, ShieldCheck } from "lucide-react";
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
import { Menu, MenuContent, MenuItem, MenuTrigger, Popover, Tip } from "./ui/overlays";

const PAGES = {
  "/": ["Übersicht", House],
  "/maerkte": ["Märkte", Globe],
  "/chart": ["Chart", CandlestickChart],
  "/nachrichten": ["Nachrichten", Newspaper],
  "/scanner": ["Scanner", Radar],
  "/analyst": ["Analyst", BrainCircuit],
  "/portfolio": ["Portfolio", Briefcase],
  "/risiko": ["Risiko", ShieldCheck],
  "/orders": ["Paper-Trading", ListOrdered],
  "/alarme": ["Alarme", BellRing],
  "/einstellungen": ["Einstellungen", Settings],
} as const;
type Path = keyof typeof PAGES;
const HEADER: Path[] = ["/", "/maerkte", "/chart", "/nachrichten", "/scanner", "/analyst", "/portfolio", "/risiko"];
const TABS: Path[] = ["/", "/chart", "/scanner", "/portfolio", "/risiko"];
const MENU: Path[] = ["/nachrichten", "/maerkte", "/analyst", "/orders", "/alarme", "/einstellungen"];

const round = "relative grid size-10 shrink-0 place-items-center rounded-full border border-line text-foreground hover:border-control hover:bg-raised sm:size-11 [&_svg]:size-4.5";

function MoreMenu() {
  const auth = useAuth();
  const router = useRouter();
  const path = usePathname();
  const logout = useAction(() => api("/auth/logout", { method: "POST" }), {
    onSuccess: () => {
      router.replace("/login");
      setTimeout(() => location.reload(), 50);
    },
  });
  return (
    <Menu>
      <MenuTrigger className={round} aria-label="Weitere Seiten und Konto">
        <Ellipsis />
      </MenuTrigger>
      <MenuContent>
        {MENU.map((href) => {
          const [label, Icon] = PAGES[href];
          return (
            <MenuItem key={href} asChild className={cn(HEADER.includes(href) && "lg:hidden")}>
              <Link href={href} aria-current={path === href ? "page" : undefined} className="aria-[current=page]:font-semibold">
                <Icon aria-hidden /> {label}
              </Link>
            </MenuItem>
          );
        })}
        <p className="mt-1.5 max-w-64 truncate border-t px-3 pt-3 pb-1 text-xs text-muted-foreground">{auth.data?.email}</p>
        <MenuItem disabled={logout.isPending} onSelect={() => logout.mutate(undefined)}>
          <LogOut aria-hidden /> Abmelden
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}

/** Meldet nur, was vom Normalfall abweicht: Demo-Kurse, Verbindungsabbruch, stehender Hintergrunddienst. */
function Condition() {
  const connection = useConnection();
  const status = useStatus();
  const mode = status.data?.active;
  const stalled = connection === "open" && status.data && !status.data.worker_alive;
  return (
    <div className="flex items-center gap-1.5 sm:gap-2" role="status">
      {mode && mode !== "live" && (
        <Tip content={mode === "demo" ? "Alle Kurse sind künstlich erzeugt. Reale Daten aktivierst du in den Einstellungen." : "Einige Werte haben keinen Datenanbieter und zeigen Demo-Kurse. Sie sind einzeln gekennzeichnet."}>
          <Badge tone="info" tabIndex={0}>
            {mode === "demo" ? "Demo-Daten" : <><span className="sm:max-lg:hidden xl:hidden">Teils Demo</span><span className="max-sm:hidden lg:max-xl:hidden">Teilweise Demo</span></>}
          </Badge>
        </Tip>
      )}
      {(connection === "offline" || stalled) && (
        <Tip content={stalled ? "Verbindung steht, aber der Hintergrunddienst läuft nicht. Kurse und Alarme pausieren." : "Die Live-Verbindung wird automatisch wieder aufgebaut."}>
          <Badge tone="warning" tabIndex={0}>
            {stalled ? "Pausiert" : "Getrennt"}
          </Badge>
        </Tip>
      )}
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
        <button type="button" className={round} aria-label={unread ? `Benachrichtigungen, ${unread} ungelesen` : "Benachrichtigungen"}>
          <Bell />
          {unread > 0 && <span className="num absolute -top-0.5 -right-0.5 min-w-4.5 rounded-full bg-accent px-1 text-center text-[11px] leading-4.5 font-semibold text-primary-foreground">{unread > 99 ? "99+" : unread}</span>}
        </button>
      }
    >
      <div className="sticky top-0 flex items-center justify-between border-b bg-popover py-2.5 pr-3 pl-5">
        <h2 className="font-semibold">Benachrichtigungen</h2>
        <Button size="sm" variant="ghost" disabled={!unread || read.isPending} onClick={() => read.mutate(undefined)}>
          Alle gelesen
        </Button>
      </div>
      {list.data?.items.length ? (
        <ul>
          {list.data.items.map((item) => (
            <li key={item.id} className="border-b px-5 py-3.5 last:border-0">
              <div className="flex items-baseline justify-between gap-3">
                {item.symbol ? (
                  <Link href={chartHref(item.symbol)} className={cn("hover:text-accent", !item.read_at && "font-medium")}>
                    {item.title}
                  </Link>
                ) : (
                  <span className={cn(!item.read_at && "font-medium")}>{item.title}</span>
                )}
                <span className="shrink-0 text-2xs text-muted-foreground" title={when(item.created_at)}>
                  <TimeAgo value={item.created_at} />
                </span>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {item.body}{" "}
                {item.url && (
                  <a href={item.url} target="_blank" rel="noreferrer noopener" className="whitespace-nowrap underline underline-offset-2 hover:text-foreground">
                    Meldung lesen
                  </a>
                )}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <Empty icon={Bell} title="Noch keine Benachrichtigungen">
          Ausgelöste Alarme, ausgeführte Orders und wichtige Meldungen zu deinen Aktien erscheinen hier.
        </Empty>
      )}
    </Popover>
  );
}

function Footer() {
  const status = useStatus();
  const connection = useConnection();
  const sources = status.data?.providers.filter((p) => p.used && !["demo", "rss"].includes(p.name)).map((p) => p.label) ?? [];
  return (
    <footer className={cn(frameOf(usePathname()), "mt-28 pb-28 text-sm text-muted-foreground lg:mt-36 lg:pb-12")}>
      <p className="max-w-3xl">
        {status.data && (status.data.active === "demo" ? "Alle Kurse sind künstlich erzeugte Demo-Daten. " : sources.length > 0 && `Daten von ${sources.length > 1 ? `${sources.slice(0, -1).join(", ")} und ${sources.at(-1)}` : sources[0]}. `)}
        {connection === "open" ? "Sie treffen laufend ein. " : ""}
        Atlas handelt nur mit Spielgeld und gibt Hinweise, keine Anlageberatung.
      </p>
    </footer>
  );
}

/** Der Chart nutzt die ganze Breite, Kopf und Fuß gehen mit. */
const frameOf = (path: string) => (path === "/chart" ? "mx-auto w-full max-w-[1680px] px-5" : "page");

export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const path = usePathname();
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
    <div className="min-h-dvh overflow-x-clip">
      <a href="#inhalt" className="sr-only z-50 rounded-full bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        Zum Inhalt springen
      </a>
      <header className="sticky top-0 z-30 bg-background">
        <div className={cn(frameOf(path), "flex h-17 items-center gap-1.5 sm:gap-2 lg:h-20")}>
          <Link href="/" className="mr-0.5 rounded-sm min-[380px]:mr-1.5" aria-label="Atlas, zur Übersicht">
            <Logo size="mark" className="h-6 min-[380px]:h-7 sm:hidden" />
            <Logo className="h-5.5 max-sm:hidden xl:h-6" />
          </Link>
          <Condition />
          <nav aria-label="Hauptnavigation" className="mr-3 ml-auto flex gap-3.5 max-lg:hidden xl:gap-6.5">
            {HEADER.map((href) => (
              <Link key={href} href={href} aria-current={path === href ? "page" : undefined} className="py-3 text-sm font-medium text-muted-foreground hover:text-accent aria-[current=page]:text-foreground">
                {PAGES[href][0]}
              </Link>
            ))}
          </nav>
          <Tip content="Wert suchen (Strg K)">
            <button type="button" onClick={() => setSearch(true)} aria-label="Wert suchen" className={cn(round, "max-lg:ml-auto")}>
              <Search />
            </button>
          </Tip>
          <NotificationBell />
          <MoreMenu />
        </div>
      </header>
      <main id="inhalt" className={path === "/" ? "" : cn(frameOf(path), path === "/chart" ? "pt-6" : "pt-8 lg:pt-14")}>
        {children}
      </main>
      <Footer />
      <nav aria-label="Schnellzugriff" className="fixed inset-x-0 bottom-0 z-30 border-t bg-background pb-[env(safe-area-inset-bottom)] lg:hidden">
        <div className="mx-auto flex max-w-xl px-2">
          {TABS.map((href) => {
            const [label, Icon] = PAGES[href];
            return (
              <Link key={href} href={href} aria-current={path === href ? "page" : undefined} className="flex min-w-0 flex-1 flex-col items-center gap-1 py-2.5 text-2xs font-medium text-muted-foreground aria-[current=page]:text-foreground">
                <Icon className="size-5" aria-hidden />
                {label}
              </Link>
            );
          })}
        </div>
      </nav>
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
