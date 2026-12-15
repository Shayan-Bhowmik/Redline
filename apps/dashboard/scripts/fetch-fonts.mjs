// Fetches Satoshi at build time instead of committing it: the ITF Free Font License allows
// self-hosting on our own site but not redistributing the font file through a public repository.
// The URL is the official Fontshare CDN file and the hash pins its exact bytes.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

const FONT_URL =
  "https://cdn.fontshare.com/wf/NWBQYJIM7GCZ5XWD7D26ARB3VDY55ZRT/K63EV2KZIGKLE7RANQ2U42S6SVHU5RJ7/X6XYTKIVDUW7GZTZPZNN4EUM5KH54KHF.woff2";
const SHA256 = "e739aff9b4d02c264341d6d4872edcda28e79373aeda936f659566a1cd3eb47f";
const OUT = new URL("../src/fonts/Satoshi-Variable.woff2", import.meta.url);

const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

if (existsSync(OUT) && sha256(readFileSync(OUT)) === SHA256) process.exit(0);

const res = await fetch(FONT_URL, { signal: AbortSignal.timeout(30_000) });
if (!res.ok) throw new Error(`Satoshi download failed: HTTP ${res.status}`);
const bytes = Buffer.from(await res.arrayBuffer());
if (sha256(bytes) !== SHA256) throw new Error("Satoshi download does not match the pinned SHA-256");
mkdirSync(new URL(".", OUT), { recursive: true });
writeFileSync(OUT, bytes);
console.log("Fetched Satoshi-Variable.woff2");
