import type { Metadata } from "next";

import { AppShell } from "@/components/app-shell";
import { RequireAuth } from "@/components/require-auth";

export const metadata: Metadata = {
  title: { default: "Overview", template: "%s · Redline" },
  robots: { index: false }, // signed-in pages: nothing for search engines
};

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <AppShell>{children}</AppShell>
    </RequireAuth>
  );
}
