"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { type ReactNode, useEffect } from "react";
import { Shell } from "@/components/shell";
import { ErrorNote } from "@/components/ui/misc";
import { LiveProvider } from "@/lib/live";
import { useAuth } from "@/lib/queries";

export default function AppLayout({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const router = useRouter();
  const client = useQueryClient();
  useEffect(() => {
    // Abgelaufene Sitzung: Status neu laden, die Weiterleitung unten folgt daraus.
    const onExpired = () => void client.invalidateQueries({ queryKey: ["auth"] });
    window.addEventListener("atlas:unauthorized", onExpired);
    return () => window.removeEventListener("atlas:unauthorized", onExpired);
  }, [client]);
  const signedOut = auth.data?.authenticated === false;
  useEffect(() => {
    if (signedOut) router.replace("/login");
  }, [signedOut, router]);

  if (auth.error && !auth.data) {
    return (
      <div className="mx-auto max-w-lg p-8">
        <ErrorNote error={auth.error} retry={() => void auth.refetch()} />
      </div>
    );
  }
  if (!auth.data?.authenticated) return null;
  return (
    <LiveProvider>
      <Shell>{children}</Shell>
    </LiveProvider>
  );
}
