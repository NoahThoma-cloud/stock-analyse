"use client";

import { Button } from "@/components/ui/button";

export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div role="alert" className="page flex flex-col items-start gap-4 py-16">
      <h1 className="title-2 max-w-lg">Diese Ansicht konnte nicht geladen werden</h1>
      <p className="text-base text-muted-foreground">Deine Daten sind davon nicht betroffen.</p>
      <Button variant="primary" onClick={reset}>
        Erneut versuchen
      </Button>
    </div>
  );
}
