import { describe, expect, it, vi } from "vitest";

import { createResilientFetch, ServerUnavailableError } from "./resilient-fetch";

const URL_ = "http://api.test/me";
const ok = () => new Response("{}", { status: 200 });
const status = (code: number) => () => new Response("", { status: code });
const networkError = () => {
  throw new TypeError("fetch failed");
};

/** Fake fetch: plays the given steps in order; each step returns a Response or throws. */
function setup(steps: Array<(request: Request) => Response | Promise<Response>>, budgetMs = 90_000) {
  const calls: Request[] = [];
  const sleeps: number[] = [];
  const waking: boolean[] = [];
  let clock = 0;
  const fetchImpl = vi.fn(async (request: Request) => {
    calls.push(request);
    const step = steps[Math.min(calls.length - 1, steps.length - 1)];
    return step(request);
  });
  const resilient = createResilientFetch({
    attemptTimeoutMs: 50,
    budgetMs,
    slowAfterMs: 10_000,
    onWaking: (on) => waking.push(on),
    fetchImpl,
    sleep: async (ms) => {
      sleeps.push(ms);
      clock += ms;
    },
    now: () => clock,
  });
  return { resilient, calls, sleeps, waking };
}

describe("resilient fetch", () => {
  it("returns a fast answer once, without the waking state", async () => {
    const { resilient, calls, waking } = setup([ok]);
    expect((await resilient(new Request(URL_))).status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(waking).toEqual([]);
  });

  it("retries network errors with backoff and shows, then clears, the waking state", async () => {
    const { resilient, calls, sleeps, waking } = setup([networkError, networkError, ok]);
    expect((await resilient(new Request(URL_))).status).toBe(200);
    expect(calls).toHaveLength(3);
    expect(sleeps).toEqual([1000, 2000]);
    expect(waking).toEqual([true, false]);
  });

  it.each([502, 503, 504])("retries %i from the proxy while the service starts", async (code) => {
    const { resilient, calls } = setup([status(code), ok]);
    expect((await resilient(new Request(URL_))).status).toBe(200);
    expect(calls).toHaveLength(2);
  });

  it.each([400, 401, 403, 404, 409, 422, 429, 500])("does not retry %i", async (code) => {
    const { resilient, calls, waking } = setup([status(code), ok]);
    expect((await resilient(new Request(URL_))).status).toBe(code);
    expect(calls).toHaveLength(1);
    expect(waking).toEqual([]);
  });

  it("caps the backoff at 8 seconds", async () => {
    const { resilient, sleeps } = setup([networkError, networkError, networkError, networkError, networkError, ok]);
    await resilient(new Request(URL_));
    expect(sleeps).toEqual([1000, 2000, 4000, 8000, 8000]);
  });

  it("gives up with ServerUnavailableError when the budget runs out", async () => {
    const { resilient, sleeps, waking } = setup([networkError], 10_000);
    await expect(resilient(new Request(URL_))).rejects.toBeInstanceOf(ServerUnavailableError);
    expect(sleeps.reduce((a, b) => a + b, 0)).toBeLessThanOrEqual(10_000);
    expect(waking).toEqual([true, false]);
  });

  it("returns the last proxy error when the budget runs out", async () => {
    const { resilient } = setup([status(503)], 5_000);
    expect((await resilient(new Request(URL_))).status).toBe(503);
  });

  it("retries a timed-out GET", async () => {
    const hang = (request: Request) =>
      new Promise<Response>((_, reject) => request.signal.addEventListener("abort", () => reject(request.signal.reason)));
    const { resilient, calls } = setup([hang, ok]);
    expect((await resilient(new Request(URL_))).status).toBe(200);
    expect(calls).toHaveLength(2);
  });

  it("does not retry a timed-out POST, which may have reached the server", async () => {
    const hang = (request: Request) =>
      new Promise<Response>((_, reject) => request.signal.addEventListener("abort", () => reject(request.signal.reason)));
    const { resilient, calls } = setup([hang, ok]);
    const post = new Request(URL_, { method: "POST", body: '{"code":"x"}' });
    await expect(resilient(post)).rejects.toMatchObject({ name: "TimeoutError" });
    expect(calls).toHaveLength(1);
  });

  it("resends the same POST body after a network error", async () => {
    const { resilient, calls } = setup([networkError, ok]);
    await resilient(new Request(URL_, { method: "POST", body: '{"code":"abc"}' }));
    expect(calls).toHaveLength(2);
    expect(await calls[1].text()).toBe('{"code":"abc"}');
  });

  it("stops when the caller cancels", async () => {
    const controller = new AbortController();
    const { resilient, calls } = setup([
      () => {
        controller.abort();
        throw new DOMException("aborted", "AbortError");
      },
      ok,
    ]);
    await expect(resilient(new Request(URL_, { signal: controller.signal }))).rejects.toThrow();
    expect(calls).toHaveLength(1);
  });

  it("shows the waking state for a request that is merely slow", async () => {
    const waking: boolean[] = [];
    const resilient = createResilientFetch({
      attemptTimeoutMs: 1_000,
      budgetMs: 5_000,
      slowAfterMs: 10,
      onWaking: (on) => waking.push(on),
      fetchImpl: () => new Promise((resolve) => setTimeout(() => resolve(ok()), 60)),
    });
    expect((await resilient(new Request(URL_))).status).toBe(200);
    expect(waking).toEqual([true, false]);
  });
});
