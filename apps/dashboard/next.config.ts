import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export only (PRD: no server-side rendering); `next build` writes the site to out/.
  output: "export",
  // Every page is written as page/index.html, so any static host serves /app and /login as-is.
  trailingSlash: true,
  // Stop `next dev` from writing AGENTS.md (instructions for AI tools); CLAUDE.md is this repo's.
  agentRules: false,
  experimental: { agentUpgrade: false },
};

export default nextConfig;
