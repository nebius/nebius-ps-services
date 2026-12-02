import createClient from "openapi-fetch";
import type { paths } from "./generated/api";

/** Generated path/operation types bind the canonical public client surface. */
export function createAPIClient(fetcher: typeof fetch) {
  return createClient<paths>({ fetch: fetcher, credentials: "same-origin" });
}
