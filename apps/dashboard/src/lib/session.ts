// The signed-in session, kept in memory only (ADR-004): never in localStorage, sessionStorage or a
// cookie, so it is gone after a reload and never reaches other tabs.

export type EndReason = "expired" | "signed-out";
export type Session = { token: string; expiresAt: number };

// Treat the token as expired a little early, so a request never leaves with a token that dies
// on the way.
const SKEW_MS = 30_000;

let session: Session | null = null;
let endReason: EndReason | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();

const emit = () => listeners.forEach((listener) => listener());

export function startSession(token: string, expiresInSeconds: number, now = Date.now()): void {
  clearTimeout(timer);
  const expiresAt = now + expiresInSeconds * 1000 - SKEW_MS;
  session = { token, expiresAt };
  endReason = null;
  timer = setTimeout(() => endSession("expired"), Math.max(0, expiresAt - now));
  emit();
}

export function endSession(reason: EndReason): void {
  clearTimeout(timer);
  if (session === null) return;
  session = null;
  endReason = reason;
  emit();
}

/** The current token, or null when there is none or it has expired (a sleeping laptop skips timers). */
export function currentToken(now = Date.now()): string | null {
  if (session && now >= session.expiresAt) endSession("expired");
  return session?.token ?? null;
}

export const getSession = (): Session | null => session;
export const getEndReason = (): EndReason | null => endReason;

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Where to go after sign-in: only paths inside the app, never another site (`//evil.example`). */
export function safeNext(path: string | null | undefined): string {
  if (!path || !/^\/app(\/|\?|$)/.test(path) || path.includes("//") || path.includes("\\")) {
    return "/app";
  }
  return path;
}
