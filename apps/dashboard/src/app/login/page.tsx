"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

import { Logo } from "@/components/logo";
import { buttonVariants } from "@/components/ui/button";
import { API_URL } from "@/lib/config";
import { NEXT_KEY } from "@/lib/next-path";

const REASONS: Record<string, string> = {
  expired: "Your session ended. Sessions last an hour; sign in again to continue.",
  "signed-out": "You signed out.",
};

function Login() {
  const params = useSearchParams();
  const reason = REASONS[params.get("reason") ?? ""];
  const next = params.get("next");

  useEffect(() => {
    // Remember where to return; GitHub's round trip cannot carry it. A path, not a secret.
    if (next) sessionStorage.setItem(NEXT_KEY, next);
  }, [next]);

  return (
    <>
      {reason && <p className="mb-6 text-muted-foreground">{reason}</p>}
      <a href={`${API_URL}/auth/github/login`} className={buttonVariants({ className: "w-full sm:w-auto" })}>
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
    </main>
  );
}
