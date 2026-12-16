import type { Metadata } from "next";

export const metadata: Metadata = { title: { default: "Repositories", template: "%s · Redline" } };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
