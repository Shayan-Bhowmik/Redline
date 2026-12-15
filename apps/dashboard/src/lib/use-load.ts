"use client";
import { useCallback, useEffect, useState } from "react";

import { errorMessage } from "@/lib/api/errors";

export type Load<T> =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: T };

/** Runs `loader` once on mount; `retry` runs it again. The loader throws (or rejects) to fail. */
export function useLoad<T>(loader: () => Promise<T>): Load<T> & { retry: () => void } {
  const [state, setState] = useState<Load<T>>({ status: "loading" });

  const run = useCallback(() => {
    loader()
      .then((data) => setState({ status: "ready", data }))
      .catch((caught: unknown) => setState({ status: "error", message: errorMessage(caught) }));
  }, [loader]);

  useEffect(run, [run]);

  const retry = useCallback(() => {
    setState({ status: "loading" });
    run();
  }, [run]);

  return { ...state, retry };
}

/** The data of an openapi-fetch result, or throw its error so `useLoad` shows it. */
export function must<T>(result: { data?: T; error?: unknown }): T {
  if (result.data === undefined) throw result.error ?? new Error("empty response");
  return result.data;
}
