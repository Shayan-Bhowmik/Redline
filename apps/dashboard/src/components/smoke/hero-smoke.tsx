"use client";
import dynamic from "next/dynamic";
import { useEffect, useState, useSyncExternalStore } from "react";

import { cn } from "@/lib/utils";

import { canAnimate, subscribe, WIDE } from "./can-animate";

// three.js and the shader download only when they will run: never on phones, with reduced
// motion, or without WebGL. Those get the still images rendered from the same shader.
// Even then they wait for the first interaction, so they never compete with the first paint.
const SmokeCanvas = dynamic(() => import("./smoke-canvas"), { ssr: false });

/** Smoke behind the hero: a still image first, the live shader faded in over it when allowed. */
export function HeroSmoke() {
  const live = useSyncExternalStore(subscribe, canAnimate, () => false);
  const [ready, setReady] = useState(false);
  const [woken, setWoken] = useState(false);
  useEffect(() => {
    const events = ["pointermove", "pointerdown", "keydown", "scroll"] as const;
    const wake = () => {
      setWoken(true);
      events.forEach((e) => window.removeEventListener(e, wake));
    };
    events.forEach((e) => window.addEventListener(e, wake, { passive: true }));
    return () => events.forEach((e) => window.removeEventListener(e, wake));
  }, []);
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 -z-10 overflow-hidden">
      <picture>
        <source media={WIDE} srcSet="/smoke-wide.webp" />
        <img src="/smoke-tall.webp" alt="" decoding="async" className="size-full object-cover" />
      </picture>
      {live && woken && (
        <div className={cn("absolute inset-0 transition-opacity duration-1000", ready ? "opacity-100" : "opacity-0")}>
          <SmokeCanvas onReady={() => setReady(true)} />
        </div>
      )}
      {/* Fade the smoke into the page below the hero. */}
      <div className="absolute inset-x-0 bottom-0 h-40 bg-gradient-to-b from-transparent to-background" />
    </div>
  );
}
