"use client";

import * as React from "react";
import { useRouter } from "next/navigation";

import { Logo } from "@/components/layout/logo";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { useSession } from "@/hooks/use-session";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  const { token, me } = useSession();
  const router = useRouter();

  React.useEffect(() => {
    if (token && me) router.replace("/chat");
  }, [token, me, router]);

  return (
    <div className="bg-muted/40 flex min-h-screen flex-col">
      <header className="flex items-center justify-between px-6 py-4">
        <Logo />
        <ThemeToggle />
      </header>
      <main className="flex flex-1 items-center justify-center px-4 pb-16">
        <div className="w-full max-w-sm">{children}</div>
      </main>
    </div>
  );
}
