// Global "waking the server" state: true while any request is waiting for the sleeping free
// backend (Render spins a free service down after 15 idle minutes; waking takes about a minute).
let waiting = 0;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

export function setWaking(on: boolean): void {
  waiting = Math.max(0, waiting + (on ? 1 : -1));
  emit();
}

export const isWaking = (): boolean => waiting > 0;

export function subscribeWaking(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
