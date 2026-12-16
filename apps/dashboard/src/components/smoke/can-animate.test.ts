import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

function setup({ wide, reduce, webgl }: { wide: boolean; reduce: boolean; webgl: boolean }) {
  const getContext = vi.fn(() => (webgl ? { getExtension: () => null } : null));
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("min-width") ? wide : reduce }));
  vi.stubGlobal("document", { createElement: () => ({ getContext }) });
  return getContext;
}

describe("canAnimate", () => {
  beforeEach(() => vi.resetModules()); // the WebGL probe result is cached per module
  afterEach(() => vi.unstubAllGlobals());
  const load = async () => (await import("./can-animate")).canAnimate;

  it("runs the shader on a wide screen with motion and WebGL", async () => {
    setup({ wide: true, reduce: false, webgl: true });
    expect((await load())()).toBe(true);
  });

  it.each([
    ["a phone-width screen", { wide: false, reduce: false, webgl: true }],
    ["reduced motion", { wide: true, reduce: true, webgl: true }],
    ["no WebGL", { wide: true, reduce: false, webgl: false }],
  ])("keeps the still image for %s", async (_, env) => {
    setup(env);
    expect((await load())()).toBe(false);
  });

  it("never probes WebGL on a phone, so the probe costs nothing there", async () => {
    const getContext = setup({ wide: false, reduce: false, webgl: true });
    (await load())();
    expect(getContext).not.toHaveBeenCalled();
  });
});
