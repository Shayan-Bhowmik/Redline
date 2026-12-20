import Link from "next/link";

import { Logo } from "@/components/logo";
import { buttonVariants } from "@/components/ui/button";
import { CONTACT_URL, REPO_URL } from "@/lib/site";
import { cn } from "@/lib/utils";

const LINK = "inline-flex h-11 items-center underline-offset-4 hover:text-foreground hover:underline";

/** Footer of the public pages (landing, demo, privacy, terms, not found). */
export function SiteFooter() {
  return (
    <footer className="border-t border-border px-5 py-6 text-sm text-faint sm:px-10">
      <div className="mx-auto flex max-w-[1200px] flex-col items-center justify-between gap-2 sm:flex-row">
        <p>A private student project · Apache-2.0 license</p>
        <nav aria-label="Footer" className="flex flex-wrap justify-center gap-x-6">
          <Link href="/demo/" className={LINK}>
            Demo
          </Link>
          <Link href="/privacy/" className={LINK}>
            Privacy
          </Link>
          <Link href="/terms/" className={LINK}>
            Terms
          </Link>
          <a href={CONTACT_URL} className={LINK}>
            Contact
          </a>
          <a href={REPO_URL} className={LINK}>
            Source on GitHub
          </a>
        </nav>
      </div>
    </footer>
  );
}

/** A plain public page: logo header, one column of text, footer. */
export function TextPage({ title, updated, children }: { title: string; updated?: string; children: React.ReactNode }) {
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-btn focus:bg-foreground focus:px-4 focus:py-2 focus:text-background">
        Skip to content
      </a>
      <header className="mx-auto flex h-20 max-w-[1200px] items-center justify-between px-5 sm:px-10">
        <Link href="/" aria-label="Redline home">
          <Logo />
        </Link>
        <Link href="/login/" className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
          Sign in
        </Link>
      </header>
      <main id="main" className="mx-auto max-w-[720px] px-5 pt-12 pb-24 sm:px-10">
        <h1 className="title-fade font-display text-page">{title}</h1>
        {updated && <p className="mt-3 text-faint">Last updated {updated}</p>}
        <div className="prose-doc mt-10">{children}</div>
      </main>
      <SiteFooter />
    </>
  );
}
