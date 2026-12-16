// The site's public address, fixed at build time (static export). Needed for absolute URLs in
// the sitemap, robots.txt and link previews; set NEXT_PUBLIC_SITE_URL to the Vercel URL (P6-06).
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000").replace(/\/+$/, "");
export const SITE_DESCRIPTION =
  "Redline reviews Terraform, GitHub Actions, Dockerfiles, secrets and Python in pull requests and comments on the exact line.";
export const REPO_URL = "https://github.com/Shayan-Bhowmik/Redline";
export const CONTACT_URL = `${REPO_URL}/issues`;
