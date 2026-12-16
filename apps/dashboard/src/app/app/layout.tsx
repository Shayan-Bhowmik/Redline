import type { Metadata } from "next";

import { AppShell } from "@/components/app-shell";
import { RequireAuth } from "@/components/require-auth";

export const metadata: Metadata = { title: { default: "Overview", template: "%s · Redline" } };

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <AppShell>{children}</AppShell>
    </RequireAuth>
  );
}
