"use client";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { useSession } from "@/lib/hooks";
import { getEndReason } from "@/lib/session";

/** Client-side route guard (static export: there is no server to check). */
export function RequireAuth({ children }: { children: React.ReactNode }) {
  const session = useSession();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (session) return;
    const query = new URLSearchParams({ next: pathname + window.location.search });
    const reason = getEndReason();
    if (reason) query.set("reason", reason);
    router.replace(`/login?${query}`);
  }, [session, pathname, router]);

  return session ? children : null;
}
