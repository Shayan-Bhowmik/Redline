"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { buttonVariants } from "@/components/ui/button";
import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { NEXT_KEY } from "@/lib/next-path";
import { safeNext, startSession } from "@/lib/session";

// The sign-in code works once. React runs effects twice in development, so remember which codes
// were already sent.
const sent = new Set<string>();

function Callback() {
  const router = useRouter();
  const params = useSearchParams();
  const [code] = useState(() => params.get("code"));
  const [error, setError] = useState<string | null>(code ? null : "This sign-in link has no code.");

  useEffect(() => {
    if (!code || sent.has(code)) return;
    sent.add(code);
    window.history.replaceState(null, "", "/auth/callback/"); // keep the code out of history
    api()
      .POST("/auth/token", { body: { code } })
      .then(({ data, error }) => {
        if (!data) return setError(errorMessage(error));
        startSession(data.token, data.expires_in);
        const next = safeNext(sessionStorage.getItem(NEXT_KEY));
        sessionStorage.removeItem(NEXT_KEY);
        router.replace(next);
      })
      .catch((caught: unknown) => setError(errorMessage(caught)));
  }, [code, router]);

  if (error) {
    return (
      <>
        <h1 className="mb-4 font-display text-page">Sign-in failed</h1>
        <p className="mb-8 max-w-[420px] text-muted-foreground">{error}</p>
        <Link href="/login" className={buttonVariants()}>
          Try again
        </Link>
      </>
    );
  }
  return (
    <>
      <span aria-hidden className="mb-6 size-6 animate-spin rounded-full border-2 border-white/25 border-t-brand" />
      <h1 className="font-display text-page">Signing you in</h1>
    </>
  );
}

export default function CallbackPage() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center px-5 text-center">
      <Suspense>
        <Callback />
      </Suspense>
    </main>
  );
}
