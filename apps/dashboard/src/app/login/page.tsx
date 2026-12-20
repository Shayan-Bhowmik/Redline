"use client";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { Suspense, useEffect, useSyncExternalStore } from "react";


import { Logo } from "@/components/logo";
import { buttonVariants } from "@/components/ui/button";
import { API_URL } from "@/lib/config";
import { NEXT_KEY } from "@/lib/next-path";

const REASONS: Record<string, string> = {
  expired: "Your session ended. Sessions last an hour; sign in again to continue.",
  "signed-out": "You signed out.",
};

const noChanges = () => () => {}; // the page's origin never changes

function Login() {
  const params = useSearchParams();
  const reason = REASONS[params.get("reason") ?? ""];
  const next = params.get("next");
  // The API sends sign-in back here only for a per-commit Vercel preview, else to production.
  const origin = useSyncExternalStore(noChanges, () => window.location.origin, () => "");
  const returnTo = origin ? `?${new URLSearchParams({ return_to: origin })}` : "";

  useEffect(() => {
    // Remember where to return; GitHub's round trip cannot carry it. A path, not a secret.
    if (next) sessionStorage.setItem(NEXT_KEY, next);
  }, [next]);

  return (
    <>
      {reason && <p className="mb-6 text-muted-foreground">{reason}</p>}
      <a href={`${API_URL}/auth/github/login${returnTo}`} className={buttonVariants({ className: "w-full sm:w-auto" })}>
        Sign in with GitHub
      </a>
    </>
  );
}

export default function LoginPage() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center px-5 text-center">
      <Logo />
      <h1 className="title-fade mt-10 mb-4 font-display text-[40px]/[42px] tracking-[-0.5px] sm:text-section">Sign in</h1>
      <p className="mb-10 max-w-[420px] text-muted-foreground">
        Redline uses your GitHub account to show the repositories where its app is installed.
      </p>
      <Suspense>
        <Login />
      </Suspense>
      <Link href="/demo/" className="mt-6 inline-flex h-11 items-center text-muted-foreground underline underline-offset-4 hover:text-foreground">
        Or see a review without signing in
      </Link>
    </main>
  );
}
