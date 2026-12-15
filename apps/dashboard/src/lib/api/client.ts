// Typed client for the Redline API. Paths, parameters and response bodies come from
// schema.d.ts, generated from openapi.json (`npm run api:generate`); never edit that by hand.
import createClient from "openapi-fetch";

import { API_URL } from "@/lib/config";
import { currentToken, endSession } from "@/lib/session";

import { createResilientFetch, DEFAULTS } from "./resilient-fetch";
import type { components, paths } from "./schema";
import { setWaking } from "./waking";

export type Schemas = components["schemas"];
export type Api = ReturnType<typeof createApi>;
type Fetch = (request: Request) => Promise<Response>;

export function createApi(baseUrl: string, token?: string, fetchImpl?: Fetch) {
  return createClient<paths>({
    baseUrl,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    fetch: fetchImpl,
  });
}

const resilientFetch = createResilientFetch({ ...DEFAULTS, onWaking: setWaking });

// A 401 on a signed-in request means the token expired or was rejected: end the session, and the
// route guard sends the user to sign in again.
async function appFetch(request: Request): Promise<Response> {
  const response = await resilientFetch(request);
  if (response.status === 401 && request.headers.has("Authorization")) endSession("expired");
  return response;
}

/** The dashboard's client: current token, timeouts, retries and the waking state. */
export function api(): Api {
  return createApi(API_URL, currentToken() ?? undefined, appFetch);
}
