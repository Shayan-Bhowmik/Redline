import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { currentToast, dismissToast, toast } from "./toast";

describe("toast", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    dismissToast();
    vi.useRealTimers();
  });

  it("hides a success message after 5 seconds", () => {
    toast("success", "Settings saved.");
    vi.advanceTimersByTime(4999);
    expect(currentToast()?.text).toBe("Settings saved.");
    vi.advanceTimersByTime(1);
    expect(currentToast()).toBeNull();
  });

  it("keeps an error until it is dismissed", () => {
    toast("error", "Could not save.");
    vi.advanceTimersByTime(60_000);
    expect(currentToast()?.kind).toBe("error");
    dismissToast();
    expect(currentToast()).toBeNull();
  });

  it("an error replacing a success is not hidden by the success timer", () => {
    toast("success", "Saved.");
    toast("error", "Could not save.");
    vi.advanceTimersByTime(10_000);
    expect(currentToast()?.text).toBe("Could not save.");
  });
});
