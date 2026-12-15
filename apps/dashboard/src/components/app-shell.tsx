"use client";
import { LayoutGrid } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback } from "react";

import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api/client";
import { endSession } from "@/lib/session";
import { must, useLoad } from "@/lib/use-load";
import { cn } from "@/lib/utils";

// Pages are added here as their tickets land (Repositories P5-05, Reviews P5-06, Analytics P5-08).
const NAV = [{ href: "/app/", label: "Overview", icon: LayoutGrid }];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const me = useLoad(useCallback(async () => must(await api().GET("/me")), []));
  const login = me.status === "ready" ? me.data.login : null;

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[248px_1fr]">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-btn focus:bg-foreground focus:px-4 focus:py-2 focus:text-background">
        Skip to content
      </a>
      <aside className="flex items-center justify-between border-b border-border px-5 py-4 lg:sticky lg:top-0 lg:h-dvh lg:flex-col lg:items-stretch lg:justify-start lg:border-r lg:border-b-0 lg:px-4 lg:py-6">
        <div className="lg:px-2.5 lg:pb-8">
          <Logo />
        </div>
        <nav aria-label="Main" className="hidden lg:block">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = pathname === href || pathname === href.slice(0, -1);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative mb-1 flex h-11 items-center gap-3 rounded-[12px] px-3.5 text-muted-foreground hover:text-foreground",
                  active && "border border-border bg-surface-2 text-foreground before:absolute before:top-3 before:bottom-3 before:-left-px before:w-[3px] before:rounded-full before:bg-brand",
                )}
              >
                <Icon aria-hidden className="size-[18px]" />
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center gap-3 lg:mt-auto lg:flex-col lg:items-stretch">
          {login && (
            <span className="flex items-center gap-2.5 text-muted-foreground lg:px-2.5">
              <span aria-hidden className="grid size-8 place-items-center rounded-full bg-surface-2 font-medium text-foreground uppercase">
                {login[0]}
              </span>
              <span className="hidden sm:inline">{login}</span>
            </span>
          )}
          <Button variant="outline" size="sm" onClick={() => endSession("signed-out")}>
            Sign out
          </Button>
        </div>
      </aside>
      <main id="main" className="relative overflow-hidden px-5 py-8 sm:px-9">
        <div aria-hidden className="pointer-events-none absolute -top-72 -right-48 h-[600px] w-[800px] bg-[radial-gradient(closest-side,rgb(255_255_255/0.07),transparent)]" />
        <div className="relative">{children}</div>
      </main>
    </div>
  );
}
