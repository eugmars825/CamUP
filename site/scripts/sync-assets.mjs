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

const socialSrc = path.join(repoRoot, "docs", "social-preview.png");
if (!fs.existsSync(socialSrc)) throw new Error(`Missing social preview: ${socialSrc}`);
fs.copyFileSync(socialSrc, path.join(siteRoot, "public", "social-preview.png"));

const videoSrc = path.join(repoRoot, "docs", "camup-demo-16x9.mp4");
if (!fs.existsSync(videoSrc)) throw new Error(`Missing demo video: ${videoSrc}`);
fs.copyFileSync(videoSrc, path.join(outDir, "camup-demo-16x9.mp4"));

console.log(`Synced ${files.length} CamUP screenshots, demo reel, social preview, and favicon.svg`);
