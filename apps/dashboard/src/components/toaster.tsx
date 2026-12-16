"use client";
import { CircleAlert, CircleCheck, X } from "lucide-react";
import { useSyncExternalStore } from "react";

import { currentToast, dismissToast, subscribeToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

/** Shows the current toast. The live regions stay mounted so screen readers announce new text. */
export function Toaster() {
  const toast = useSyncExternalStore(subscribeToast, currentToast, () => null);
  const error = toast?.kind === "error";
  return (
    <div className="pointer-events-none fixed inset-x-4 top-4 z-50 flex justify-center sm:inset-x-auto sm:right-6 sm:top-6">
      <div role="status" className="contents">{toast && !error && <Message key={toast.id} text={toast.text} error={false} />}</div>
      <div role="alert" className="contents">{toast && error && <Message key={toast.id} text={toast.text} error />}</div>
    </div>
  );
}

function Message({ text, error }: { text: string; error: boolean }) {
  const Icon = error ? CircleAlert : CircleCheck;
  return (
    <div className="glass pointer-events-auto flex max-w-[420px] items-start gap-3 rounded-tile border border-border py-3 pr-2 pl-4 shadow-card motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-top-2">
      <Icon aria-hidden className={cn("mt-0.5 size-[18px] shrink-0", error ? "text-sev-critical" : "text-ok")} />
      <p className="flex-1 py-px">{text}</p>
      <button type="button" onClick={dismissToast} aria-label="Dismiss" className="relative -my-1 grid size-8 shrink-0 place-items-center rounded-btn before:absolute before:-inset-1.5 text-muted-foreground hover:bg-surface-2 hover:text-foreground">
        <X aria-hidden className="size-4" />
      </button>
    </div>
  );
}
