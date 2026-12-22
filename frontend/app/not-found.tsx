import Link from "next/link";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="page min-h-dvh pt-6">
      <Logo size="large" className="h-10 sm:h-12" />
      <h1 className="title-2 mt-[16vh] max-w-lg">Diese Seite gibt es nicht</h1>
      <p className="mt-4 text-base text-muted-foreground">Vielleicht wurde sie verschoben oder der Link ist unvollständig.</p>
      <Button asChild variant="primary" size="lg" className="mt-8">
        <Link href="/">Zur Übersicht</Link>
      </Button>
    </main>
  );
}
