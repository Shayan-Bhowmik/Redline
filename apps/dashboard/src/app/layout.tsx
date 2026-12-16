import type { Metadata, Viewport } from "next";

import { WakingBanner } from "@/components/waking-banner";

import { inter, jetbrains, satoshi } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Redline", template: "%s · Redline" }, // each route sets its own name
  description: "Review bot for infrastructure pull requests.",
};

export const viewport: Viewport = { themeColor: "#000000" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${satoshi.variable} ${inter.variable} ${jetbrains.variable}`}>
      <body>
        <WakingBanner />
        {children}
      </body>
    </html>
  );
}
