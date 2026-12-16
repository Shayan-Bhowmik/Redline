// Next 16.5.1 names static-export prefetch files from an OS path, so a Windows build writes
// out/login/__next.login/__PAGE__.txt where the router requests out/login/__next.login.__PAGE__.txt,
// and every page logs a 404. Builds on Linux (CI, Vercel) are already right; there this finds nothing.
// shortcut: works around next/dist/export/index.js collectSegmentPaths; drop it once Next uses posix paths there.
import { readdirSync, renameSync, rmSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const OUT = fileURLToPath(new URL("../out", import.meta.url));

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(join(dir, e.name)) : [join(dir, e.name)]));
}

function fix(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const path = join(dir, entry.name);
    if (!entry.name.startsWith("__next.")) {
      fix(path);
      continue;
    }
    for (const file of files(path)) renameSync(file, join(dir, `${entry.name}.${relative(path, file).split(sep).join(".")}`));
    rmSync(path, { recursive: true });
  }
}

fix(OUT);
