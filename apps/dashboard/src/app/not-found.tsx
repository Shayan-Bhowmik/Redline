import type { Metadata } from "next";
import Link from "next/link";

import { TextPage } from "@/components/site-chrome";
import { buttonVariants } from "@/components/ui/button";

export const metadata: Metadata = { title: "Page not found", robots: { index: false } };

export default function NotFound() {
  return (
    <TextPage title="Page not found">
      <p>There is no page at this address. It may have moved, or the link may have a typo.</p>
      <div className="mt-8 flex flex-col gap-3.5 sm:flex-row sm:gap-5">
        <Link href="/" className={buttonVariants()}>
          Go to the home page
        </Link>
        <Link href="/app/" className={buttonVariants({ variant: "outline" })}>
          Open the dashboard
        </Link>
      </div>
    </TextPage>
  );
}
