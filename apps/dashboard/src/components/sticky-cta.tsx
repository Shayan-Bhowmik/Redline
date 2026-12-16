"use client";
import Link from "next/link";
import { useEffect, useState } from "react";

import { buttonVariants } from "@/components/ui/button";

/** Phones only: a sign-in bar at the bottom while neither the hero's nor the closing sign-in
 * button is on screen, so a call to action is always one tap away and never shown twice. */
export function StickyCta({ watch }: { watch: string[] }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const targets = watch.map((id) => document.getElementById(id)).filter((el) => el !== null);
    const onScreen = new Set<Element>();
    const observer = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (e.isIntersecting) onScreen.add(e.target);
        else onScreen.delete(e.target);
      }
      // Before the first scroll the hero is visible; once a target was seen, trust the set.
      setShow(onScreen.size === 0 && window.scrollY > 0);
    });
    targets.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, [watch]);

  if (!show) return null;
  return (
    <div className="glass fixed inset-x-0 bottom-0 z-40 border-t border-border px-5 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] motion-safe:animate-in motion-safe:fade-in motion-safe:slide-in-from-bottom-4 md:hidden">
      <Link href="/login/" className={buttonVariants({ className: "w-full" })}>
        Sign in with GitHub
      </Link>
    </div>
  );
}
