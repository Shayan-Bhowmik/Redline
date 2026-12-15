// Typed client for the Redline API. Paths, parameters and response bodies come from
// schema.d.ts, generated from openapi.json (`npm run api:generate`); never edit that by hand.
import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Api = ReturnType<typeof createApi>;

export function createApi(baseUrl: string, token?: string) {
  return createClient<paths>({
    baseUrl,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
}
