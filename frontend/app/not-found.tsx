import Link from "next/link";
import { Logo } from "@/components/logo";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 px-4 text-center">
      <Logo />
      <h1 className="text-xl font-semibold">Diese Seite gibt es nicht</h1>
      <Link href="/" className="text-primary underline underline-offset-4">
        Zum Dashboard
      </Link>
    </main>
  );
}
