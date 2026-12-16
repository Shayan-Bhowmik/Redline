// One message at a time, shown by <Toaster />; a new one replaces the old.
export type Toast = { id: number; kind: "success" | "error"; text: string };

let current: Toast | null = null;
let nextId = 1;
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

/** Success fades after 5 s; an error stays until dismissed or replaced, so it cannot be missed. */
export function toast(kind: Toast["kind"], text: string): void {
  clearTimeout(timer);
  current = { id: nextId++, kind, text };
  emit();
  if (kind === "success") timer = setTimeout(dismissToast, 5000);
}

export function dismissToast(): void {
  clearTimeout(timer);
  current = null;
  emit();
}

export const currentToast = (): Toast | null => current;

export function subscribeToast(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
