"use client";

import { Button } from "@/components/ui/button";

export default function PageError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div role="alert" className="mx-auto flex max-w-md flex-col items-start gap-3 py-16">
      <h1 className="text-xl font-semibold">Diese Ansicht konnte nicht geladen werden</h1>
      <p className="text-muted-foreground">Deine Daten sind davon nicht betroffen.</p>
      <Button variant="primary" onClick={reset}>
        Erneut versuchen
      </Button>
    </div>
  );
}
