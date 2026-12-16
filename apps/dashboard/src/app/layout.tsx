import type { Metadata, Viewport } from "next";

import { WakingBanner } from "@/components/waking-banner";
import { SITE_DESCRIPTION, SITE_URL } from "@/lib/site";

import { inter, jetbrains, satoshi } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Redline", template: "%s · Redline" }, // each route sets its own name
  description: SITE_DESCRIPTION,
  openGraph: { type: "website", siteName: "Redline", title: "Redline", description: SITE_DESCRIPTION },
  twitter: { card: "summary_large_image" },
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
