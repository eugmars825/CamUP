import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const siteRoot = path.resolve(__dirname, "..");
const repoRoot = path.resolve(siteRoot, "..");
const outDir = path.join(siteRoot, "public", "media");

fs.rmSync(outDir, { recursive: true, force: true });
fs.mkdirSync(outDir, { recursive: true });

const files = [
  "01-live-dock-dark.png",
  "02-destinations.png",
  "03-backup-history.png",
  "04-rules-daylight.png",
];

for (const name of files) {
  const src = path.join(repoRoot, "docs", "screenshots", name);
  if (!fs.existsSync(src)) throw new Error(`Missing asset: ${src}`);
  fs.copyFileSync(src, path.join(outDir, name));
}

const iconSrc = path.join(repoRoot, "docs", "icon.svg");
if (!fs.existsSync(iconSrc)) throw new Error(`Missing icon: ${iconSrc}`);
fs.copyFileSync(iconSrc, path.join(siteRoot, "public", "favicon.svg"));
console.log(`Synced ${files.length} CamUP screenshots and favicon.svg`);
