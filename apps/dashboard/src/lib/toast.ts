// One message at a time, shown by <Toaster />; a new one replaces the old.
export type Toast = { id: number; kind: "success" | "error"; text: string };

let current: Toast | null = null;
let nextId = 1;
let timer: ReturnType<typeof setTimeout> | undefined;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

export function toast(kind: Toast["kind"], text: string, ms = 5000): void {
  clearTimeout(timer);
  current = { id: nextId++, kind, text };
  emit();
  timer = setTimeout(dismissToast, ms);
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
