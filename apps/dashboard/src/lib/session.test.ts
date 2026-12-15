import { afterEach, describe, expect, it, vi } from "vitest";

import { currentToken, endSession, getEndReason, getSession, safeNext, startSession, subscribeSession } from "./session";

afterEach(() => endSession("signed-out"));

describe("session", () => {
  it("keeps the token until 30 seconds before it expires", () => {
    startSession("t1", 3600, 0);
    expect(currentToken(3_569_999)).toBe("t1");
    expect(currentToken(3_570_000)).toBeNull();
    expect(getEndReason()).toBe("expired");
  });

  it("ends by itself when the expiry timer fires", () => {
    vi.useFakeTimers();
    try {
      const listener = vi.fn();
      const unsubscribe = subscribeSession(listener);
      startSession("t2", 60, Date.now());
      vi.advanceTimersByTime(30_000);
      expect(getSession()).toBeNull();
      expect(getEndReason()).toBe("expired");
      expect(listener).toHaveBeenCalledTimes(2); // started, ended
      unsubscribe();
    } finally {
      vi.useRealTimers();
    }
  });

  it("signs out on request", () => {
    startSession("t3", 3600);
    endSession("signed-out");
    expect(currentToken()).toBeNull();
    expect(getEndReason()).toBe("signed-out");
  });

  it("is never written to web storage", () => {
    const setItem = vi.fn();
    vi.stubGlobal("localStorage", { setItem });
    vi.stubGlobal("sessionStorage", { setItem });
    startSession("t4", 3600);
    expect(setItem).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

describe("safeNext", () => {
  it.each([
    ["/app", "/app"],
    ["/app/reviews?repo=3", "/app/reviews?repo=3"],
    ["/app/reviews/12#finding-4", "/app/reviews/12#finding-4"],
  ])("keeps %s", (input, expected) => expect(safeNext(input)).toBe(expected));

  it.each([null, "", "/", "/login", "https://evil.example/app", "//evil.example/app", "/app//evil", "/app\\evil", "/apple"])(
    "replaces %s with /app",
    (input) => expect(safeNext(input)).toBe("/app"),
  );
});
