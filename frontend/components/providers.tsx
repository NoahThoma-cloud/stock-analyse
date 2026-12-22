"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Toaster } from "sonner";
import { ApiError } from "@/lib/api";
import { TooltipProvider } from "./ui/overlays";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 10_000,
            // 503 heißt: Der Server hat alle Datenquellen bereits versucht.
            retry: (count, err) => count < 2 && (!(err instanceof ApiError) || err.status === 0 || (err.status >= 500 && err.status !== 503)),
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
      <Toaster
        theme="dark"
        position="bottom-right"
        mobileOffset={{ bottom: "calc(76px + env(safe-area-inset-bottom))" }}
        toastOptions={{ style: { background: "var(--color-popover)", border: "1px solid var(--color-line)", color: "var(--color-foreground)", fontFamily: "var(--font-sans)" } }}
      />
    </QueryClientProvider>
  );
}
