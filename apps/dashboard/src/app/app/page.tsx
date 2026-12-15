"use client";
import { useCallback, useEffect, useState } from "react";

import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { api, type Schemas } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { endSession } from "@/lib/session";

type State = { status: "loading" } | { status: "error"; message: string } | { status: "ready"; me: Schemas["Me"] };

// Signed-in shell. The Overview content (numbers, recent reviews) is ticket P5-04.
export default function AppHome() {
  const [state, setState] = useState<State>({ status: "loading" });

  const fetchMe = useCallback(() => {
    api()
      .GET("/me")
      .then(({ data, error }) => setState(data ? { status: "ready", me: data } : { status: "error", message: errorMessage(error) }))
      .catch((caught: unknown) => setState({ status: "error", message: errorMessage(caught) }));
  }, []);

  useEffect(fetchMe, [fetchMe]);

  const retry = () => {
    setState({ status: "loading" });
    fetchMe();
  };

  return (
    <div className="min-h-dvh">
      <header className="flex items-center justify-between px-5 py-5 sm:px-10">
        <Logo />
        <div className="flex items-center gap-4">
          {state.status === "ready" && <span className="text-muted-foreground">{state.me.login}</span>}
          <Button variant="outline" size="sm" onClick={() => endSession("signed-out")}>
            Sign out
          </Button>
        </div>
      </header>
      <main className="px-5 py-10 sm:px-10">
        <h1 className="title-fade font-display text-[36px]/[40px] tracking-[-0.4px] sm:text-page">Overview</h1>
        {state.status === "loading" && (
          <div aria-busy className="mt-6 h-6 w-64 animate-pulse rounded-full bg-surface-2" />
        )}
        {state.status === "error" && (
          <div role="alert" className="mt-6 max-w-[520px] rounded-tile border border-border bg-card p-6">
            <p className="mb-4 text-muted-foreground">{state.message}</p>
            <Button onClick={retry}>Try again</Button>
          </div>
        )}
        {state.status === "ready" && (
          <p className="mt-2 text-muted-foreground">Signed in as {state.me.login}.</p>
        )}
      </main>
    </div>
  );
}
