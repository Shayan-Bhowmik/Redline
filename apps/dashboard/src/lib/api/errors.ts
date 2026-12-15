import { ServerUnavailableError } from "./resilient-fetch";

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1) + (text.endsWith(".") ? "" : ".");

/** Every problem the API listed: settings checks answer 422 with a list of strings, and request
 * validation with a list of {msg} objects. Empty when the error carries no list. */
export function errorDetails(error: unknown): string[] {
  const detail = error && typeof error === "object" && "detail" in error ? error.detail : undefined;
  if (!Array.isArray(detail)) return [];
  return detail
    .map((item: unknown) => (typeof item === "string" ? item : item && typeof item === "object" && "msg" in item ? String(item.msg) : ""))
    .filter(Boolean)
    .map(sentence);
}

/** A short, user-facing message for a failed API call. */
export function errorMessage(error: unknown): string {
  if (error instanceof ServerUnavailableError) {
    return "The server did not wake up in time. It may still be starting; try again in a moment.";
  }
  if (error instanceof TypeError) return "Could not reach the server. Check your connection and try again.";
  if (error && typeof error === "object" && "detail" in error && typeof error.detail === "string") {
    return sentence(error.detail);
  }
  const details = errorDetails(error);
  if (details.length) return details.join(" ");
  return "Something went wrong. Try again.";
}
