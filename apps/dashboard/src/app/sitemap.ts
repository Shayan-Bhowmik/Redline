import type { MetadataRoute } from "next";

import { SITE_URL } from "@/lib/site";

export const dynamic = "force-static";

/** Public pages only; the dashboard needs a sign-in and is kept out of search results. */
export default function sitemap(): MetadataRoute.Sitemap {
  return ["/", "/demo/", "/login/", "/privacy/", "/terms/"].map((path) => ({ url: `${SITE_URL}${path}` }));
}
