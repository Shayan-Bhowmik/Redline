export const WIDE = "(min-width: 768px)";
export const STILL = "(prefers-reduced-motion: reduce)";

let webgl: boolean | undefined;
function hasWebGL(): boolean {
  if (webgl === undefined) {
    const context = document.createElement("canvas").getContext("webgl");
    webgl = context !== null;
    context?.getExtension("WEBGL_lose_context")?.loseContext(); // free the probe
  }
  return webgl;
}

/** The live smoke runs only on wide screens, with motion allowed and WebGL available. */
export const canAnimate = () => matchMedia(WIDE).matches && !matchMedia(STILL).matches && hasWebGL();

export function subscribe(onChange: () => void) {
  const queries = [matchMedia(WIDE), matchMedia(STILL)];
  queries.forEach((q) => q.addEventListener("change", onChange));
  return () => queries.forEach((q) => q.removeEventListener("change", onChange));
}
