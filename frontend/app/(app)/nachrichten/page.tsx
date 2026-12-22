"use client";

import { Newspaper } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Headline, NewsStory, newsKey, Origin, Reports } from "@/components/news";
import { Button } from "@/components/ui/button";
import { Empty, Load, PageHeader, Segments } from "@/components/ui/misc";
import type { MyNews } from "@/lib/api-types";
import { isImportant, newsHeadline, stories } from "@/lib/news";
import { useMyNews, useNews } from "@/lib/queries";

const STEP = 8;

export default function NewsPage() {
  const news = useMyNews();
  return (
    <Load query={news} rows={8}>
      {(data) => <Overview data={data} />}
    </Load>
  );
}

function Overview({ data }: { data: MyNews }) {
  const [scope, setScope] = useState<"all" | "held">("all");
  const [shown, setShown] = useState(STEP);
  const mine = scope === "held" ? data.items.filter((n) => n.symbols?.some((s) => data.held.includes(s))) : data.items;
  const all = stories(mine);
  const important = all.filter((s) => isImportant(s.lead));
  const others = all.filter((s) => !isImportant(s.lead));
  const reports = scope === "held" ? data.reports.filter((r) => r.held) : data.reports;
  const undated = data.undated.filter((s) => scope === "all" || data.held.includes(s)).map((s) => data.names[s] ?? s);
  const today = new Date().toISOString().slice(0, 10);
  return (
    <>
      <PageHeader title={newsHeadline(important, data.names)} description="Sortiert nach festen Regeln: Meldungen, die Kurse oft bewegen, stehen oben. Ob der Kurs steigt oder fällt, sagt das nicht.">
        {data.held.length > 0 && data.watched.length > 0 && <Segments label="Umfang" value={scope} onChange={setScope} options={[["all", "Depot und Watchlist"], ["held", "Nur Depot"]]} />}
      </PageHeader>
      <div className="grid gap-x-20 gap-y-16 lg:grid-cols-[minmax(0,1fr)_19rem]">
        <div>
          {important.length > 0 && (
            <ul>
              {important.map((s) => (
                <NewsStory key={newsKey(s.lead)} story={s} names={data.names} large />
              ))}
            </ul>
          )}
          {others.length > 0 && (
            <section className={important.length ? "mt-14" : ""}>
              <h2 className="mb-4 text-lg font-semibold tracking-tight">Weitere Meldungen</h2>
              <ul>
                {others.slice(0, shown).map((s) => (
                  <NewsStory key={newsKey(s.lead)} story={s} names={data.names} />
                ))}
              </ul>
              {others.length > shown && (
                <Button className="mt-4" onClick={() => setShown(shown + STEP * 2)}>
                  Mehr anzeigen
                </Button>
              )}
            </section>
          )}
          {!all.length && (
            <Empty icon={Newspaper} title={data.held.length + data.watched.length ? "Keine Meldungen aus den letzten 14 Tagen" : "Noch keine Werte ausgewählt"} className="border-t px-0 sm:px-0">
              {data.held.length + data.watched.length ? "Sobald eine Quelle etwas zu deinen Werten meldet, erscheint es hier." : "Setze Werte auf die Watchlist oder erfasse dein Depot, dann sammelt Atlas die Nachrichten dazu."}
              <Button asChild>
                <Link href="/maerkte">Werte auswählen</Link>
              </Button>
            </Empty>
          )}
          {data.gaps.length > 0 && <p className="mt-8 max-w-prose text-sm text-warning">Zu {data.gaps.map((s) => data.names[s] ?? s).join(", ")} antwortet gerade keine Nachrichtenquelle.</p>}
        </div>
        <div className="grid content-start gap-y-14">
          <section>
            <h2 className="mb-5 text-lg font-semibold tracking-tight">Nächste Quartalszahlen</h2>
            <Reports reports={reports} undated={undated} today={today} />
          </section>
          <Economy />
        </div>
      </div>
    </>
  );
}

function Economy() {
  const news = useNews();
  return (
    <section>
      <h2 className="mb-4 text-lg font-semibold tracking-tight">Notenbanken und Gesamtmarkt</h2>
      <Load query={news} rows={4}>
        {(items) =>
          items.length ? (
            <ul>
              {items.slice(0, 6).map((item) => (
                <li key={newsKey(item)} className="border-t py-3.5">
                  <Headline item={item} />
                  <Origin item={item} className="mt-1 text-xs" />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-muted-foreground">Gerade keine Meldungen.</p>
          )
        }
      </Load>
    </section>
  );
}
