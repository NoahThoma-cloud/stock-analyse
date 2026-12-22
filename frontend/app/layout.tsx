import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Atlas AI", template: "%s, Atlas AI" },
  description: "Persönliches Trading- und Investment-Dashboard",
  robots: { index: false, follow: false },
};
export const viewport: Viewport = { viewportFit: "cover", themeColor: "#000000", colorScheme: "dark" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="de">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
