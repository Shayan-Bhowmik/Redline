"use client";
import dynamic from "next/dynamic";
import { useState, useSyncExternalStore } from "react";

import { cn } from "@/lib/utils";

import { canAnimate, subscribe, WIDE } from "./can-animate";

// three.js and the shader download only when they will run: never on phones, with reduced
// motion, or without WebGL. Those get the still images rendered from the same shader.
const SmokeCanvas = dynamic(() => import("./smoke-canvas"), { ssr: false });

/** Smoke behind the hero: a still image first, the live shader faded in over it when allowed. */
export function HeroSmoke() {
  const live = useSyncExternalStore(subscribe, canAnimate, () => false);
  const [ready, setReady] = useState(false);
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 -z-10 overflow-hidden">
      <picture>
        <source media={WIDE} srcSet="/smoke-wide.webp" />
        <img src="/smoke-tall.webp" alt="" decoding="async" className="size-full object-cover" />
      </picture>
      {live && (
        <div className={cn("absolute inset-0 transition-opacity duration-1000", ready ? "opacity-100" : "opacity-0")}>
          <SmokeCanvas onReady={() => setReady(true)} />
        </div>
      )}
      {/* Fade the smoke into the page below the hero. */}
      <div className="absolute inset-x-0 bottom-0 h-40 bg-gradient-to-b from-transparent to-background" />
    </div>
  );
}
