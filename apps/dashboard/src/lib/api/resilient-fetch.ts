// fetch with a timeout per attempt and retries for a sleeping backend. While the free Render
// service starts, requests fail (network or CORS error on Render's loading page), time out, or
// get 502/503/504 from Render's proxy. Those are retried with backoff within one overall budget.

export type ResilientOptions = {
  attemptTimeoutMs: number; // one attempt gives up after this long
  budgetMs: number; // all attempts together, sized for a cold start of about a minute
  slowAfterMs: number; // show the waking state when a request is still pending after this
  onWaking: (on: boolean) => void;
  fetchImpl?: (request: Request) => Promise<Response>;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
};

export const DEFAULTS = { attemptTimeoutMs: 15_000, budgetMs: 90_000, slowAfterMs: 2_500 };

/** The backend did not answer within the whole budget. */
export class ServerUnavailableError extends Error {
  constructor() {
    super("The server did not wake up in time.");
    this.name = "ServerUnavailableError";
  }
}

const RETRY_STATUSES = new Set([502, 503, 504]);
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

const realSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
const isTimeout = (error: unknown) => error instanceof DOMException && error.name === "TimeoutError";

export function createResilientFetch(options: ResilientOptions) {
  const { attemptTimeoutMs, budgetMs, slowAfterMs, onWaking } = options;
  const fetchImpl = options.fetchImpl ?? ((request: Request) => fetch(request));
  const sleep = options.sleep ?? realSleep;
  const now = options.now ?? Date.now;

  return async function resilientFetch(request: Request): Promise<Response> {
    const started = now();
    // A timed-out POST may still have reached the server (a sign-in code works once), so only
    // safe methods are retried after a timeout.
    const safe = SAFE_METHODS.has(request.method);
    let waking = false;
    const showWaking = () => {
      if (!waking) {
        waking = true;
        onWaking(true);
      }
    };
    const slowTimer = setTimeout(showWaking, slowAfterMs);

    try {
      for (let attempt = 1; ; attempt++) {
        let last: Response | undefined;
        try {
          const signal = AbortSignal.any([request.signal, AbortSignal.timeout(attemptTimeoutMs)]);
          const response = await fetchImpl(new Request(request.clone(), { signal }));
          if (!RETRY_STATUSES.has(response.status)) return response;
          last = response;
          showWaking();
        } catch (error) {
          if (request.signal.aborted) throw error; // the caller cancelled
          if (isTimeout(error) && !safe) throw error;
          showWaking();
        }
        const delay = Math.min(1000 * 2 ** (attempt - 1), 8000);
        if (now() - started + delay > budgetMs) {
          if (last) return last;
          throw new ServerUnavailableError();
        }
        await sleep(delay);
      }
    } finally {
      clearTimeout(slowTimer);
      if (waking) onWaking(false);
    }
  };
}
