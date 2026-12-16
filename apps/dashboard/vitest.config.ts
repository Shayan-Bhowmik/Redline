import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // West of UTC, so code that formats a UTC day in local time shows the day before and fails.
  test: { environment: "node", include: ["src/**/*.test.ts"], env: { TZ: "America/Los_Angeles" } },
});
