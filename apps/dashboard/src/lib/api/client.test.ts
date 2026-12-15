import { afterEach, describe, expect, it, vi } from "vitest";

import { currentToken, endSession, getEndReason, startSession } from "@/lib/session";

import { api } from "./client";

afterEach(() => {
  endSession("signed-out");
  vi.unstubAllGlobals();
});

describe("dashboard api client", () => {
  it("sends the in-memory token as a bearer token", async () => {
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(async () => Response.json({ id: 1, login: "octo", avatar_url: null }));
    vi.stubGlobal("fetch", fetchMock);
    startSession("tok", 3600);
    const { data } = await api().GET("/me");
    expect(data?.login).toBe("octo");
    const request = fetchMock.mock.calls[0][0];
    expect(request.headers.get("Authorization")).toBe("Bearer tok");
  });

  it("ends the session on 401, so the guard sends the user to sign in", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "invalid or expired token" }, { status: 401 })));
    startSession("tok", 3600);
    await api().GET("/me");
    expect(currentToken()).toBeNull();
    expect(getEndReason()).toBe("expired");
  });
});
