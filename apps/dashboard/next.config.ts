import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export only (PRD: no server-side rendering); `next build` writes the site to out/.
  output: "export",
};

export default nextConfig;
