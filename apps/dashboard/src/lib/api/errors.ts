import { ServerUnavailableError } from "./resilient-fetch";

/** A short, user-facing message for a failed API call. */
export function errorMessage(error: unknown): string {
  if (error instanceof ServerUnavailableError) {
    return "The server did not wake up in time. It may still be starting; try again in a moment.";
  }
  if (error instanceof TypeError) return "Could not reach the server. Check your connection and try again.";
  if (error && typeof error === "object" && "detail" in error && typeof error.detail === "string") {
    return error.detail.charAt(0).toUpperCase() + error.detail.slice(1) + ".";
  }
  return "Something went wrong. Try again.";
}
