import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { PipelineDiagram } from "./components/PipelineDiagram";
import {
  ArrowRightIcon,
  ArrowUpIcon,
  CameraDockIcon,
  CamUPWordmark,
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  CopyIcon,
  ExpandIcon,
  HeroSunAperture,
  LayersIcon,
  MarqueeGlyph,
  MenuIcon,
  MoonIcon,
  SunBurstIcon,
  SunIcon,
} from "./components/Icons";

type Theme = "sun" | "dusk";
type Material = "acrylic" | "mica" | "solid";
type IndexGroup = "releases" | "capabilities" | "faq";
type NavSection = "about" | "console" | "workflow" | "specs" | "downloads";

const spring = { type: "spring" as const, stiffness: 450, damping: 36, mass: 0.8 };

const NAV_ITEMS: Array<{ id: NavSection; label: string; href: string }> = [
  { id: "about", label: "About", href: "#about" },
  { id: "console", label: "Console", href: "#console" },
  { id: "workflow", label: "Workflow", href: "#workflow" },
  { id: "specs", label: "Specs", href: "#specs" },
  { id: "downloads", label: "Download", href: "#downloads" },
];

const MATERIALS: Array<{ id: Material; label: string; desc: string }> = [
  { id: "acrylic", label: "Acrylic", desc: "Crisp skyline frosted glass" },
  { id: "mica", label: "Mica", desc: "Blurred wallpaper-tinted wash" },
  { id: "solid", label: "Solid", desc: "Opaque flat Swiss surface" },
];

interface ShotItem {
  id: string;
  label: string;
  kind: "video" | "image";
  src: string;
  poster?: string;
  alt: string;
  caption: string;
}

const SHOTS: ShotItem[] = [
  {
    id: "reel",
    label: "Demo Reel",
    kind: "video",
    src: "./media/camup-demo-16x9.mp4",
    poster: "./media/01-live-dock-dark.png",
    alt: "CamUP v0.4.0 16:9 3D showcase video featuring Darkroom optical ingest bench, SD card dock, and verified cloud backup",
    caption: "15s 16:9 Showcase Reel: Darkroom optical ingest bench, live USB camera detection, SHA-256 verification, and cloud/NAS fan-out.",
  },
  {
    id: "dock",
    label: "Live Dock",
    kind: "image",
    src: "./media/01-live-dock-dark.png",
    alt: "CamUP Live Dock in Darkroom Acrylic Mode showing live USB camera detection for Insta360, GoPro, DJI, Sony M4ROOT, and DCIM cameras",
    caption: "Live Dock (Darkroom Acrylic): detects universal camera volumes (Insta360, GoPro, DJI, Sony M4ROOT, and DCIM) automatically.",
  },
  {
    id: "dest",
    label: "Destinations",
    kind: "image",
    src: "./media/02-destinations.png",
    alt: "CamUP Destinations view in Darkroom Acrylic Mode showing multi-target backup fan-out across clouds and NAS",
    caption: "Destinations (Darkroom Acrylic): multi-target fan-out to Google Drive, Studio NAS, and Cloudflare R2.",
  },
  {
    id: "history",
    label: "Backup History",
    kind: "image",
    src: "./media/03-backup-history.png",
    alt: "CamUP Backup History view in Darkroom Acrylic Mode with searchable SQLite deduplication ledger",
    caption: "Backup History (Darkroom Acrylic): searchable SQLite SHA-256 ledger with CSV export.",
  },
  {
    id: "rules",
    label: "Rules (Daylight)",
    kind: "image",
    src: "./media/04-rules-daylight.png",
    alt: "CamUP Rules and System in Daylight Acrylic Mode showing Appearance, Software Updates, and tray startup controls",
    caption: "Rules & System (Daylight Acrylic): Appearance, Software Updates (auto-scan and one-click verified install), and tray startup.",
  },
];

const MARQUEE_ROW_1: Array<{ text: string; glyph: "sun" | "aperture" | "asterisk" | "rings" }> = [
  { text: "Insta360 X4", glyph: "sun" },
  { text: "GoPro HERO", glyph: "aperture" },
  { text: "DJI Action / Pocket", glyph: "asterisk" },
  { text: "Sony Alpha M4ROOT", glyph: "rings" },
  { text: "Canon / Nikon / Fuji", glyph: "sun" },
  { text: "Google Drive & R2", glyph: "aperture" },
  { text: "Studio NAS", glyph: "asterisk" },
];

const MARQUEE_ROW_2: Array<{ text: string; glyph: "sun" | "aperture" | "asterisk" | "rings" }> = [
  { text: ".INSV / .GX Pairs", glyph: "rings" },
  { text: "Sony M4ROOT + XML", glyph: "sun" },
  { text: "EXIF & MP4 Dates", glyph: "aperture" },
  { text: ".CR3 / .NEF / .RAF", glyph: "asterisk" },
  { text: "SQLite SHA-256", glyph: "rings" },
  { text: "One-Click Updates", glyph: "sun" },
  { text: "macOS Frosted Glass", glyph: "aperture" },
  { text: "Windows 11 DWM", glyph: "asterisk" },
];

const CAMERAS = [
  { id: "insta360", label: "Insta360", sampleDir: "Camera01", file: "VID_20261226_091500_00_014.insv", size: "4.28 GB" },
  { id: "gopro", label: "GoPro", sampleDir: "100GOPRO", file: "GX010123.MP4", size: "3.64 GB" },
  { id: "dji", label: "DJI Action", sampleDir: "DJI_001", file: "DJI_20261225184210_0012_D.MP4", size: "2.15 GB" },
  { id: "sony", label: "Sony Alpha", sampleDir: "PRIVATE/M4ROOT/CLIP", file: "C0042.MP4", size: "5.12 GB" },
  { id: "dcim", label: "Canon / Nikon / Fuji", sampleDir: "100CANON", file: "IMG_4819.CR3", size: "48.2 MB" },
];

const TEMPLATES = [
  { id: "cam-date", label: "Camera / Date", build: (cam: string, file: string) => `CamUP/${cam}/2026-12-26/${file}` },
  { id: "date-cam", label: "Date / Camera", build: (cam: string, file: string) => `CamUP/2026-12-26/${cam}/${file}` },
  { id: "flat", label: "Shoot Flat", build: (_cam: string, file: string) => `CamUP/2026-12-26/${file}` },
];

const RELEASE_ROWS = [
  {
    platform: "Windows x64",
    file: "CamUP-v0.4.0-windows-x64.zip",
    meta: "Desktop App · Download",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-windows-x64.zip",
  },
  {
    platform: "Windows x64",
    file: "SHA256SUMS-windows-x64.txt",
    meta: "SHA-256 Checksum",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/SHA256SUMS-windows-x64.txt",
  },
  {
    platform: "macOS arm64",
    file: "CamUP-v0.4.0-macos-arm64.dmg",
    meta: "DMG Installer · Download",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-arm64.dmg",
  },
  {
    platform: "macOS arm64",
    file: "CamUP-v0.4.0-macos-arm64.zip",
    meta: "Portable ZIP · Download",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-arm64.zip",
  },
  {
    platform: "macOS arm64",
    file: "SHA256SUMS-macos-arm64.txt",
    meta: "SHA-256 Checksum",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/SHA256SUMS-macos-arm64.txt",
  },
  {
    platform: "macOS x86_64",
    file: "CamUP-v0.4.0-macos-x86_64.dmg",
    meta: "DMG Installer · Download",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-x86_64.dmg",
  },
  {
    platform: "macOS x86_64",
    file: "CamUP-v0.4.0-macos-x86_64.zip",
    meta: "Portable ZIP · Download",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-x86_64.zip",
  },
  {
    platform: "macOS x86_64",
    file: "SHA256SUMS-macos-x86_64.txt",
    meta: "SHA-256 Checksum",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/SHA256SUMS-macos-x86_64.txt",
  },
];

const CAPABILITY_ROWS = [
  {
    code: "01",
    name: "Copy-and-keep safety",
    detail: "Originals stay untouched on SD cards and Insta360+ Cloud after verified upload.",
  },
  {
    code: "02",
    name: "Universal camera roots",
    detail: "Scans DCIM, Sony PRIVATE/M4ROOT, Panasonic AVCHD, DJI_Audio, MP_ROOT, and STEREO.",
  },
  {
    code: "03",
    name: "EXIF, MP4 & RAW sidecars",
    detail: "Reads EXIF and mvhd capture dates while preserving .INSV, .LRV, .XML, .CR3, .NEF, and .RAF.",
  },
  {
    code: "04",
    name: "SQLite WAL SHA-256 ledger",
    detail: "Local database (< 1 MB) skips already-verified clips and exports full CSV history.",
  },
  {
    code: "05",
    name: "Windows 11 DWM & macOS Glass",
    detail: "Native Acrylic/Mica DWM glass on Windows (with WebView2 fallback) and frosted NSVisualEffectView glass DMGs on macOS.",
  },
  {
    code: "06",
    name: "Custom rules & safeguards",
    detail: "Map any card label or folder in Settings, with speed caps and upload-limit stops.",
  },
  {
    code: "07",
    name: "One-click verified updates",
    detail: "Checks GitHub Releases on startup or on demand, verifies SHA-256 checksums with bundled certifi roots, and self-replaces while keeping data/ intact.",
  },
];

const FAQ_ITEMS = [
  {
    q: "Does CamUP delete files from my SD card?",
    a: "No. CamUP uses a strict copy-and-keep model. Originals remain untouched on your camera card or Insta360+ Cloud library even after verification completes.",
  },
  {
    q: "Which cameras are supported out of the box?",
    a: "Insta360, GoPro, DJI (Action, Pocket, Drone, Mic), Sony Alpha (M4ROOT/SUB/XML), Canon EOS, Nikon, Fujifilm, Panasonic Lumix (AVCHD), OM System, Ricoh, Leica, Blackmagic, generic DCIM, and custom camera rules.",
  },
  {
    q: "How does CamUP date clips without YYYYMMDD filenames?",
    a: "For cameras like GoPro (GX010123.MP4), Sony (C0042.MP4), Canon (IMG_4819.CR3), and Nikon (DSC_1234.NEF), CamUP reads EXIF DateTimeOriginal and MP4/MOV mvhd headers directly before falling back to file timestamps.",
  },
  {
    q: "What cloud destinations work with CamUP?",
    a: "Google Drive, OneDrive, Cloudflare R2, S3-compatible buckets, any remote supported by bundled rclone, and direct local NAS or SMB folders. Multiple targets run in one pass.",
  },
  {
    q: "How does duplicate detection work?",
    a: "Every copied file is recorded in a local SQLite WAL ledger with its SHA-256 hash, size, and destination. Re-plugging the same card skips verified clips automatically.",
  },
  {
    q: "How do in-app software updates work?",
    a: "CamUP checks GitHub Releases on startup or on demand in Rules & System, verifies downloads against SHA256SUMS using bundled certifi CA roots, and replaces the app bundle in place without touching your data folder.",
  },
  {
    q: "Is CamUP free and source-available?",
    a: "Yes. Source code and prebuilt v0.4.0 releases are published on GitHub under the MITNC-1.0 license (source-available, excluding Anthropic, PBC) with zero telemetry or account wall.",
  },
];

const RELEASES = {
  windows: {
    label: "Windows x64",
    size: "ZIP",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-windows-x64.zip",
    cmd: `python -m pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
python -m backend.main --mode app`,
  },
  arm64: {
    label: "macOS arm64",
    size: "DMG",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-arm64.dmg",
    cmd: `# Open CamUP-v0.4.0-macos-arm64.dmg, drag to /Applications, then:
xattr -cr /Applications/CamUP.app
open -a CamUP`,
  },
  x64mac: {
    label: "macOS x86_64",
    size: "DMG",
    url: "https://github.com/eugmars825/CamUP/releases/download/v0.4.0/CamUP-v0.4.0-macos-x86_64.dmg",
    cmd: `# Open CamUP-v0.4.0-macos-x86_64.dmg, drag to /Applications, then:
xattr -cr /Applications/CamUP.app
open -a CamUP`,
  },
};

export function App() {
  const [theme, setTheme] = useState<Theme>(() =>
    typeof document !== "undefined" && document.documentElement.getAttribute("data-theme") === "dusk" ? "dusk" : "sun"
  );
  const [material, setMaterial] = useState<Material>(() => {
    if (typeof document !== "undefined") {
      const m = document.documentElement.getAttribute("data-material");
      if (m === "acrylic" || m === "mica" || m === "solid") return m;
    }
    return "acrylic";
  });
  const [matOpen, setMatOpen] = useState(false);
  const [matFocusIdx, setMatFocusIdx] = useState(0);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [scrollProgress, setScrollProgress] = useState(0);
  const [hudZones, setHudZones] = useState({
    progressOnSun: false,
    navOnSun: false,
    modesOnSun: false,
    emblemHidden: false,
  });
  const [activeSection, setActiveSection] = useState<NavSection>("about");
  const [apertureSpin, setApertureSpin] = useState(0);
  const [openIndexGroup, setOpenIndexGroup] = useState<IndexGroup | null>("releases");
  const [shotId, setShotId] = useState(SHOTS[0].id);
  const [cameraId, setCameraId] = useState(CAMERAS[0].id);
  const [tplId, setTplId] = useState(TEMPLATES[0].id);
  const [osKey, setOsKey] = useState<keyof typeof RELEASES>("windows");
  const [lightboxShotId, setLightboxShotId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const menuRef = useRef<HTMLButtonElement>(null);
  const matMenuRef = useRef<HTMLDivElement>(null);
  const matTriggerRef = useRef<HTMLButtonElement>(null);

  const prefersReducedMotion =
    typeof window !== "undefined" &&
    Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
  const shotIdx = Math.max(0, SHOTS.findIndex((s) => s.id === shotId));
  const shot = SHOTS[shotIdx];
  const lightboxShot = lightboxShotId ? SHOTS.find((s) => s.id === lightboxShotId && s.kind !== "video") ?? null : null;
  const camera = CAMERAS.find((c) => c.id === cameraId) ?? CAMERAS[0];
  const tpl = TEMPLATES.find((t) => t.id === tplId) ?? TEMPLATES[0];
  const activeMat = MATERIALS.find((m) => m.id === material) ?? MATERIALS[0];
  const previewPath = tpl.build(camera.label.replace(/\s+/g, "_"), camera.file);
  const activeRelease = RELEASES[osKey];

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("camup-site-sunshine-theme", theme); } catch {}
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute("data-material", material);
    try { localStorage.setItem("camup-site-material", material); } catch {}
  }, [material]);

  useEffect(() => {
    let raf = 0;
    const sectionIds: Exclude<NavSection, "downloads">[] = ["about", "console", "workflow", "specs"];
    const onScroll = () => {
      if (raf) return;
      raf = window.requestAnimationFrame(() => {
        raf = 0;
        const vh = window.innerHeight || 1;
        const max = Math.max(1, document.documentElement.scrollHeight - vh);
        setScrollProgress(Math.min(1, Math.max(0, window.scrollY / max)));

        const mainEl = document.getElementById("main-content");
        const mainBottom = mainEl ? mainEl.getBoundingClientRect().bottom : vh + 1000;
        setHudZones({
          progressOnSun: mainBottom <= 4,
          navOnSun: mainBottom <= 180,
          modesOnSun: mainBottom <= vh * 0.56,
          emblemHidden: mainBottom <= vh - 64,
        });

        if (mainBottom <= vh * 0.55) {
          setActiveSection("downloads");
        } else {
          let current: Exclude<NavSection, "downloads"> = "about";
          const marker = vh * 0.36;
          for (const id of sectionIds) {
            const el = document.getElementById(id);
            if (el && el.getBoundingClientRect().top <= marker) {
              current = id;
            }
          }
          setActiveSection(current);
        }
      });
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  useEffect(() => {
    if (!matOpen) return;
    const onOutside = (ev: MouseEvent) => {
      if (matMenuRef.current && !matMenuRef.current.contains(ev.target as Node)) {
        setMatOpen(false);
      }
    };
    window.addEventListener("mousedown", onOutside);
    return () => window.removeEventListener("mousedown", onOutside);
  }, [matOpen]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (matOpen) { setMatOpen(false); matTriggerRef.current?.focus(); }
        if (lightboxShotId) setLightboxShotId(null);
        if (mobileOpen) { setMobileOpen(false); menuRef.current?.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lightboxShotId, mobileOpen, matOpen]);

  const handleMatToggle = () => {
    setMatOpen((prev) => {
      const next = !prev;
      if (next) {
        const idx = MATERIALS.findIndex((m) => m.id === material);
        setMatFocusIdx(idx >= 0 ? idx : 0);
      }
      return next;
    });
  };

  const handleMatKeyDown = (ev: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!matOpen) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp" || ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        handleMatToggle();
      }
      return;
    }
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      setMatFocusIdx((i) => (i + 1) % MATERIALS.length);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      setMatFocusIdx((i) => (i - 1 + MATERIALS.length) % MATERIALS.length);
    } else if (ev.key === "Home") {
      ev.preventDefault();
      setMatFocusIdx(0);
    } else if (ev.key === "End") {
      ev.preventDefault();
      setMatFocusIdx(MATERIALS.length - 1);
    } else if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      setMaterial(MATERIALS[matFocusIdx].id);
      setMatOpen(false);
      matTriggerRef.current?.focus();
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      setMatOpen(false);
      matTriggerRef.current?.focus();
    }
  };

  const copyText = async (key: string, value: string) => {
    try { await navigator.clipboard.writeText(value); } catch {}
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1800);
  };

  const cycleMaterial = () => {
    const idx = MATERIALS.findIndex((m) => m.id === material);
    setMaterial(MATERIALS[(idx + 1) % MATERIALS.length].id);
  };

  const toggleIndexGroup = (group: IndexGroup) => {
    setOpenIndexGroup((cur) => (cur === group ? null : group));
  };

  const renderMarqueeTrack = (
    items: Array<{ text: string; glyph: "sun" | "aperture" | "asterisk" | "rings" }>,
    keyPrefix: string
  ) => (
    <div className="marquee-group" aria-hidden={keyPrefix.endsWith("-dup")}>
      {items.map((item) => (
        <span key={`${keyPrefix}-${item.text}`} className="marquee-item">
          <span className="marquee-word">{item.text}</span>
          <MarqueeGlyph variant={item.glyph} />
        </span>
      ))}
    </div>
  );

  return (
    <div className="page-shell">
      <a className="skip-link" href="#main-content">Skip to main content</a>

      <div className={`scroll-progress${hudZones.progressOnSun ? " on-sun" : ""}`} aria-hidden="true">
        <span style={{ transform: `scaleX(${scrollProgress})` }} />
      </div>

      {/* Desktop Fixed Left-Gutter HUD */}
      <aside className="left-hud" aria-label="Site navigation">
        <nav className={`hud-nav${hudZones.navOnSun ? " on-sun" : ""}`}>
          {NAV_ITEMS.map((item) => {
            const isActive = activeSection === item.id;
            return (
              <a
                key={item.id}
                href={item.href}
                className={`hud-link${isActive ? " is-active" : ""}`}
                onClick={() => setActiveSection(item.id)}
              >
                <span className="hud-prefix" aria-hidden="true">
                  <SunBurstIcon size={11} />
                </span>
                <span>{item.label}</span>
              </a>
            );
          })}
        </nav>

        <div className={`hud-modes${hudZones.modesOnSun ? " on-sun" : ""}`}>
          <div className="hud-theme-stack" role="group" aria-label="Theme mode">
            <button
              type="button"
              className={`hud-mode-btn${theme === "sun" ? " is-active" : ""}`}
              data-theme-toggle={theme === "dusk" ? "" : undefined}
              aria-pressed={theme === "sun"}
              onClick={() => setTheme("sun")}
            >
              <span className={`hud-shape${theme === "sun" ? " is-square" : ""}`} aria-hidden="true" />
              <span>SUN</span>
            </button>
            <button
              type="button"
              className={`hud-mode-btn${theme === "dusk" ? " is-active" : ""}`}
              data-theme-toggle={theme === "sun" ? "" : undefined}
              aria-pressed={theme === "dusk"}
              onClick={() => setTheme("dusk")}
            >
              <span className={`hud-shape${theme === "dusk" ? " is-square" : ""}`} aria-hidden="true" />
              <span>DUSK</span>
            </button>
          </div>

          <div className="material-menu" ref={matMenuRef} onKeyDown={handleMatKeyDown}>
            <button
              ref={matTriggerRef}
              type="button"
              className={`hud-material-btn${matOpen ? " open" : ""}`}
              aria-haspopup="listbox"
              aria-expanded={matOpen}
              aria-label={`Surface material: ${activeMat.label}`}
              data-material-trigger
              onClick={handleMatToggle}
            >
              <LayersIcon size={13} />
              <span>{activeMat.label}</span>
              <span className="material-chevron"><ChevronDownIcon size={12} /></span>
            </button>
            <div
              className={`material-popover${matOpen ? " open" : ""}`}
              role="listbox"
              aria-label="Glass surface material"
            >
              {MATERIALS.map((opt, idx) => {
                const selected = opt.id === material;
                const active = idx === matFocusIdx;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    className={`material-option${selected ? " selected" : ""}${active ? " active" : ""}`}
                    onMouseEnter={() => setMatFocusIdx(idx)}
                    onClick={() => {
                      setMaterial(opt.id);
                      setMatOpen(false);
                      matTriggerRef.current?.focus();
                    }}
                  >
                    <span className="material-option-copy">
                      <span className="material-option-label">{opt.label}</span>
                      <span className="material-option-desc">{opt.desc}</span>
                    </span>
                    {selected ? <span className="material-check"><CheckIcon size={15} /></span> : null}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <a href="#top" className={`hud-emblem${hudZones.emblemHidden ? " is-hidden" : ""}`} aria-label="CamUP home">
          <span className="brand-icon-box"><CameraDockIcon size={17} /></span>
        </a>
      </aside>

      {/* Mobile Compact Header (<= 899px only) */}
      <header className="mobile-bar">
        <a href="#top" className="mobile-brand">
          <span className="brand-icon-box brand-icon-sm"><CameraDockIcon size={15} /></span>
          <span className="mobile-brand-name">CamUP</span>
        </a>
        <div className="mobile-actions">
          <button
            type="button"
            className="mobile-ctrl-btn"
            data-mobile-material-trigger
            aria-label={`Cycle glass material (current: ${activeMat.label})`}
            onClick={cycleMaterial}
          >
            <LayersIcon size={18} />
          </button>
          <button
            type="button"
            className="mobile-ctrl-btn"
            data-mobile-theme-toggle
            aria-label={`Switch to ${theme === "sun" ? "Dusk" : "Sun"} mode`}
            onClick={() => setTheme((t) => (t === "sun" ? "dusk" : "sun"))}
          >
            {theme === "sun" ? <MoonIcon size={18} /> : <SunIcon size={18} />}
          </button>
          <button
            ref={menuRef}
            type="button"
            className="mobile-ctrl-btn"
            data-mobile-menu
            aria-label="Toggle navigation menu"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen((o) => !o)}
          >
            {mobileOpen ? <CloseIcon size={20} /> : <MenuIcon size={20} />}
          </button>
        </div>
        <AnimatePresence>
          {mobileOpen && (
            <motion.nav
              className="mobile-drawer"
              aria-label="Mobile navigation"
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.16 }}
            >
              {NAV_ITEMS.map((item) => (
                <a key={item.id} href={item.href} onClick={() => setMobileOpen(false)}>
                  {item.label}
                </a>
              ))}
              <a href="https://github.com/eugmars825/CamUP" onClick={() => setMobileOpen(false)}>
                GitHub
              </a>
              <div className="mobile-drawer-mat" role="group" aria-label="Surface material">
                {MATERIALS.map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    className={`mobile-mat-chip${material === opt.id ? " is-active" : ""}`}
                    onClick={() => {
                      setMaterial(opt.id);
                      setMobileOpen(false);
                    }}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </motion.nav>
          )}
        </AnimatePresence>
      </header>

      {/* Main Curtain sliding over Sticky Radiant Sunshine Footer */}
      <main id="main-content" className="main-curtain">
        {/* 1. 100svh Sunshine Hero */}
        <section id="top" className="hero-section">
          <span className="hero-backdrop" aria-hidden="true" />

          <div className="hero-top-grid hud-pad">
            <div className="hero-spacer" aria-hidden="true" />
            <div className="hero-manifesto">
              <p className="manifesto-lead">
                It happens like this: you plug in, CamUP backs up. Local Windows and macOS desktop backup for Insta360, GoPro, DJI, Sony, Canon, Nikon, Fujifilm, and DCIM/M4ROOT cameras. Without touching originals.
              </p>
              <div className="manifesto-meta">
                <p className="manifesto-tag">(v0.4.0 | Win11 DWM, macOS Glass &amp; One-Click Updates)</p>
                <div className="manifesto-cta-row">
                  <a className="btn-sun-pill" href="#downloads">
                    <span>Download v0.4.0</span>
                    <ArrowRightIcon size={15} />
                  </a>
                  <a className="btn-underline" href="https://github.com/eugmars825/CamUP">
                    View on GitHub
                  </a>
                </div>
              </div>
            </div>
          </div>

          <div className="hero-centerpiece">
            <button
              type="button"
              className="aperture-btn"
              data-aperture-btn
              aria-label="Rotate CamUP sun aperture"
              onClick={() => setApertureSpin((n) => n + 45)}
            >
              <span
                className="aperture-rotator"
                style={{ transform: `rotate(${apertureSpin}deg)` }}
              >
                <HeroSunAperture className="hero-aperture-svg" />
              </span>
            </button>
          </div>

          <div className="hero-floor">
            <div className="wordmark-wrap">
              <CamUPWordmark className="edge-wordmark" />
            </div>
            <div className="legal-row">
              <span>CamUP v0.4.0 · MITNC-1.0</span>
              <span>Copy-and-Keep · Local SQLite SHA-256</span>
            </div>
          </div>
        </section>

        {/* 2. Giant Display Headline & Asymmetric Editorial Bio */}
        <section id="about" className="about-section">
          <div className="hud-pad">
            <h1 className="display-title">
              Plug in your camera. Everything stays safe.{" "}
              <span className="spin-sun" aria-hidden="true">
                <SunBurstIcon size={58} />
              </span>
            </h1>

            <div className="about-grid">
              <div className="about-label">About CamUP</div>
              <div className="about-copy">
                <p>
                  Action cameras scatter shoots across paired lens videos, low-resolution proxies, subtitle telemetry, and nested DCIM folders. Manual drag-and-drop loses sidecars and breaks stitching when a clip gets skipped.
                </p>
                <p>
                  <mark className="sun-mark">
                    Every clip is verified with SHA-256 in a local SQLite ledger before rclone fans it out to your clouds and NAS.
                  </mark>
                </p>
                <p>
                  CamUP runs quietly on your own machine with zero telemetry, zero account wall, and zero deletions on your camera card. Plug in, let it run, unplug when green.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* 3. Oversized Dual Marquee + 11-Col Live Console Showcase */}
        <section id="console" className="console-section">
          <div className="hud-pad">
            <h2 className="console-eyebrow">
              Built for the cameras and clouds you actually shoot with
            </h2>
          </div>

          <div className="marquee-stack" aria-label="Supported cameras, file formats, and destinations">
            <div className="marquee-row marquee-left">
              {renderMarqueeTrack(MARQUEE_ROW_1, "r1")}
              {renderMarqueeTrack(MARQUEE_ROW_1, "r1-dup")}
            </div>
            <div className="marquee-row marquee-right">
              {renderMarqueeTrack(MARQUEE_ROW_2, "r2")}
              {renderMarqueeTrack(MARQUEE_ROW_2, "r2-dup")}
            </div>
          </div>

          <div className="hud-pad">
            <div className="console-stage">
              <span className="stage-backdrop" aria-hidden="true" />
              <div className="stage-inner">
                {shot.kind === "video" ? (
                  <div className="stage-screen-media">
                    <video
                      key={shot.id}
                      className="stage-screen-video"
                      src={shot.src}
                      poster={shot.poster}
                      autoPlay={!prefersReducedMotion}
                      loop
                      muted
                      playsInline
                      controls
                      preload="metadata"
                      aria-label={shot.alt}
                    />
                  </div>
                ) : (
                  <button
                    type="button"
                    className="stage-screen-btn"
                    data-open-lightbox
                    aria-label={`Inspect ${shot.label} screenshot full size`}
                    onClick={() => setLightboxShotId(shot.id)}
                  >
                    <AnimatePresence mode="wait">
                      <motion.img
                        key={shot.id}
                        src={shot.src}
                        alt={shot.alt}
                        width={1360}
                        height={900}
                        fetchPriority="high"
                        className="stage-screen-img"
                        initial={{ opacity: 0.9 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0.9 }}
                        transition={{ duration: 0.16 }}
                      />
                    </AnimatePresence>
                  </button>
                )}

                <div className="stage-bar">
                  <div className="stage-bar-left">
                    <span className="stage-count tabular-nums">
                      0{shotIdx + 1}/0{SHOTS.length}
                    </span>
                    <div className="stage-tablist" role="tablist" aria-label="CamUP screenshots">
                      {SHOTS.map((s) => {
                        const sel = s.id === shot.id;
                        return (
                          <button
                            key={s.id}
                            type="button"
                            role="tab"
                            aria-selected={sel}
                            className={`stage-tab${sel ? " is-active" : ""}`}
                            onClick={() => setShotId(s.id)}
                          >
                            {s.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  <div className="stage-bar-right">
                    <p className="stage-caption">{shot.caption}</p>
                    {shot.kind === "video" ? (
                      <a
                        className="hairline-btn"
                        href={shot.src}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <ExpandIcon size={14} />
                        <span>Open MP4</span>
                      </a>
                    ) : (
                      <button
                        type="button"
                        className="hairline-btn"
                        onClick={() => setLightboxShotId(shot.id)}
                      >
                        <ExpandIcon size={14} />
                        <span>Full Size</span>
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. Interactive Workflow & Path Previewer + 3-Col Detail Strip */}
        <section id="workflow" className="workflow-section">
          <div className="hud-pad">
            <div className="section-label-row">
              <span className="section-kicker">Live Path &amp; Verification</span>
              <span className="section-kicker-note">Illustrative sample filenames</span>
            </div>

            <div className="workflow-grid">
              <div className="workflow-panel">
                <div className="wf-group">
                  <span className="wf-label">CAMERA VOLUME</span>
                  <div className="wf-tablist" role="tablist" aria-label="Camera source">
                    {CAMERAS.map((c) => {
                      const sel = c.id === camera.id;
                      return (
                        <button
                          key={c.id}
                          type="button"
                          role="tab"
                          aria-selected={sel}
                          className={`wf-tab${sel ? " is-active" : ""}`}
                          onClick={() => setCameraId(c.id)}
                        >
                          {c.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="wf-group">
                  <span className="wf-label">DESTINATION TEMPLATE</span>
                  <div className="wf-tablist" role="tablist" aria-label="Folder template">
                    {TEMPLATES.map((t) => {
                      const sel = t.id === tpl.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          role="tab"
                          aria-selected={sel}
                          className={`wf-tab${sel ? " is-active" : ""}`}
                          onClick={() => setTplId(t.id)}
                        >
                          {t.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="path-output-box">
                  <p className="path-mono tabular-nums">{previewPath}</p>
                  <button
                    type="button"
                    className="hairline-btn"
                    data-copy-btn
                    onClick={() => copyText("path", previewPath)}
                  >
                    {copiedKey === "path" ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
                    <span>{copiedKey === "path" ? "Copied" : "Copy path"}</span>
                  </button>
                </div>
                <p className="path-note tabular-nums">
                  Sample source: DCIM/{camera.sampleDir}/{camera.file} ({camera.size} example). Originals stay untouched.
                </p>
              </div>

              <div className="workflow-panel workflow-panel-pipe">
                <PipelineDiagram />
              </div>
            </div>

            <div className="detail-trio">
              <article className="detail-card">
                <button
                  type="button"
                  className="detail-media"
                  aria-label="Inspect Auto USB detection screenshot"
                  onClick={() => setLightboxShotId("dock")}
                >
                  <img
                    src="./media/01-live-dock-dark.png"
                    alt="CamUP Live Dock detecting connected USB cameras"
                    width={1360}
                    height={900}
                    className="detail-crop crop-dock"
                  />
                </button>
                <div className="detail-meta">
                  <span className="detail-idx tabular-nums">01</span>
                  <div>
                    <h3 className="detail-title">Auto USB detection</h3>
                    <p className="detail-desc">Live mount watching on Windows and macOS.</p>
                  </div>
                </div>
              </article>

              <article className="detail-card">
                <button
                  type="button"
                  className="detail-media"
                  aria-label="Inspect Acrylic, Mica, and Solid glass controls screenshot"
                  onClick={() => setLightboxShotId("rules")}
                >
                  <img
                    src="./media/04-rules-daylight.png"
                    alt="CamUP Daylight Acrylic rules and glass material controls"
                    width={1360}
                    height={900}
                    className="detail-crop crop-rules"
                  />
                </button>
                <div className="detail-meta">
                  <span className="detail-idx tabular-nums">02</span>
                  <div>
                    <h3 className="detail-title">Real Acrylic, Mica &amp; Solid</h3>
                    <p className="detail-desc">Native DWM glass on Windows and frosted NSVisualEffectView glass on macOS.</p>
                  </div>
                </div>
              </article>

              <article className="detail-card">
                <button
                  type="button"
                  className="detail-media"
                  aria-label="Inspect Multi-cloud and NAS destinations screenshot"
                  onClick={() => setLightboxShotId("dest")}
                >
                  <img
                    src="./media/02-destinations.png"
                    alt="CamUP Destinations fan-out configuration"
                    width={1360}
                    height={900}
                    className="detail-crop crop-dest"
                  />
                </button>
                <div className="detail-meta">
                  <span className="detail-idx tabular-nums">03</span>
                  <div>
                    <h3 className="detail-title">Multi-cloud &amp; NAS fan-out</h3>
                    <p className="detail-desc">Google Drive, OneDrive, R2, S3, and SMB in one pass.</p>
                  </div>
                </div>
              </article>
            </div>
          </div>
        </section>

        {/* 5. Architectural Swiss Index: Releases, Capabilities & FAQ */}
        <section id="specs" className="index-section">
          <div className="hud-pad">
            <div className="index-head">
              <h2 className="display-title index-title">Index</h2>
              <span className="index-year tabular-nums">v0.4.0</span>
              <span className="index-year tabular-nums">2026</span>
            </div>

            <div className="index-list">
              {/* Group 1: Release Archives (expanded by default) */}
              <div className="index-group">
                <button
                  type="button"
                  className="index-accordion-btn"
                  aria-expanded={openIndexGroup === "releases"}
                  onClick={() => toggleIndexGroup("releases")}
                >
                  <span className="index-cat-name">Release Archives</span>
                  <span className="index-cat-count tabular-nums">08 Assets</span>
                  <span className={`index-cat-arrow${openIndexGroup === "releases" ? " is-open" : ""}`} aria-hidden="true">
                    <ArrowUpIcon size={16} />
                  </span>
                </button>
                {openIndexGroup === "releases" && (
                  <div className="index-body">
                    <div className="index-sticky-col" aria-hidden="true">
                      <span className="index-sticky-label">Release Archives</span>
                      <span className="index-sticky-sub">SHA-256 verified GitHub bundles</span>
                    </div>
                    <div className="index-rows-col">
                      {RELEASE_ROWS.map((row) => (
                        <a key={row.file} href={row.url} className="index-row">
                          <span className="index-cell-platform">{row.platform}</span>
                          <span className="index-cell-main tabular-nums">{row.file}</span>
                          <span className="index-cell-meta tabular-nums">
                            <span>{row.meta}</span>
                            <ArrowRightIcon size={14} />
                          </span>
                        </a>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Group 2: Capabilities & Footprint */}
              <div className="index-group">
                <button
                  type="button"
                  className="index-accordion-btn"
                  aria-expanded={openIndexGroup === "capabilities"}
                  onClick={() => toggleIndexGroup("capabilities")}
                >
                  <span className="index-cat-name">Capabilities &amp; Footprint</span>
                  <span className="index-cat-count tabular-nums">07 Specs</span>
                  <span className={`index-cat-arrow${openIndexGroup === "capabilities" ? " is-open" : ""}`} aria-hidden="true">
                    <ArrowUpIcon size={16} />
                  </span>
                </button>
                {openIndexGroup === "capabilities" && (
                  <div className="index-body">
                    <div className="index-sticky-col" aria-hidden="true">
                      <span className="index-sticky-label">Capabilities</span>
                      <span className="index-sticky-sub">Local-first architecture</span>
                    </div>
                    <div className="index-rows-col">
                      {CAPABILITY_ROWS.map((row) => (
                        <div key={row.code} className="index-row index-row-static">
                          <span className="index-cell-platform tabular-nums">{row.code}</span>
                          <span className="index-cell-main">{row.name}</span>
                          <span className="index-cell-meta">{row.detail}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Group 3: Questions / FAQ */}
              <div className="index-group index-group-last" id="questions">
                <button
                  type="button"
                  className="index-accordion-btn"
                  aria-expanded={openIndexGroup === "faq"}
                  onClick={() => toggleIndexGroup("faq")}
                >
                  <span className="index-cat-name">Questions</span>
                  <span className="index-cat-count tabular-nums">07 Answers</span>
                  <span className={`index-cat-arrow${openIndexGroup === "faq" ? " is-open" : ""}`} aria-hidden="true">
                    <ArrowUpIcon size={16} />
                  </span>
                </button>
                {openIndexGroup === "faq" && (
                  <div className="index-body">
                    <div className="index-sticky-col" aria-hidden="true">
                      <span className="index-sticky-label">Questions</span>
                      <span className="index-sticky-sub">Common setup details</span>
                    </div>
                    <div className="index-rows-col">
                      {FAQ_ITEMS.map((item) => (
                        <div key={item.q} className="index-row index-row-faq">
                          <strong className="index-faq-q">{item.q}</strong>
                          <p className="index-faq-a">{item.a}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* Sticky-Reveal Full-Bleed Radiant Sunshine Footer Curtain */}
      <footer id="downloads" className="sun-footer">
        <div className="hud-pad footer-inner-wrap">
          <div className="footer-grid">
            <div className="footer-col">
              <h2 className="footer-heading">Direct Downloads</h2>
              <a className="btn-underlined footer-link" href={RELEASES.windows.url}>
                Windows x64 · Portable ZIP
              </a>
              <a className="btn-underlined footer-link" href={RELEASES.arm64.url}>
                macOS arm64 · DMG Installer
              </a>
              <a className="btn-underlined footer-link" href={RELEASES.x64mac.url}>
                macOS x86_64 · DMG Installer
              </a>
              <a className="btn-underlined footer-link" href="https://github.com/eugmars825/CamUP/releases/tag/v0.4.0">
                All v0.4.0 Release Assets
              </a>
            </div>

            <div className="footer-col">
              <h2 className="footer-heading">Source &amp; Links</h2>
              <a className="btn-underlined footer-link" href="https://github.com/eugmars825/CamUP">
                GitHub Repository
              </a>
              <a className="btn-underlined footer-link" href="https://github.com/eugmars825/CamUP/blob/main/DESIGN.md">
                DESIGN.md
              </a>
              <a className="btn-underlined footer-link" href="https://github.com/eugmars825/CamUP/blob/main/LICENSE">
                MITNC-1.0 License
              </a>
              <a className="btn-underlined footer-link" href="https://github.com/eugmars825/CamUP/issues">
                Report a Bug
              </a>
              <a className="btn-underlined footer-link" href="https://eugmars.pages.dev/">
                All Projects
              </a>
              <a className="btn-underlined footer-link" href="/robots.txt">
                robots.txt
              </a>
            </div>

            <div className="footer-setup-col">
              <h2 className="footer-heading">Quick Setup</h2>
              <div className="footer-os-tabs" role="tablist" aria-label="Operating system setup">
                {(Object.keys(RELEASES) as Array<keyof typeof RELEASES>).map((key) => {
                  const sel = key === osKey;
                  return (
                    <button
                      key={key}
                      type="button"
                      role="tab"
                      aria-selected={sel}
                      className={`footer-os-tab${sel ? " is-active" : ""}`}
                      onClick={() => setOsKey(key)}
                    >
                      {RELEASES[key].label}
                    </button>
                  );
                })}
              </div>
              <pre className="footer-code"><code>{activeRelease.cmd}</code></pre>
              <div className="footer-setup-actions">
                <span className="footer-note">Win 10/11 WebView2 &amp; macOS 12+</span>
                <button
                  type="button"
                  className="footer-copy-btn"
                  data-copy-cmd
                  onClick={() => copyText("cmd", activeRelease.cmd)}
                >
                  <span>{copiedKey === "cmd" ? "Copied" : "Copy command"}</span>
                  {copiedKey === "cmd" ? <CheckIcon size={14} /> : <ArrowRightIcon size={14} />}
                </button>
              </div>
            </div>
          </div>

          <div className="footer-bottom">
            <div className="wordmark-wrap">
              <CamUPWordmark className="edge-wordmark footer-wordmark" />
            </div>
            <div className="legal-row footer-legal">
              <span>CamUP v0.4.0 · Licensed under MITNC-1.0 (Excluding Anthropic, PBC)</span>
              <span>Zero Telemetry · Copy-and-Keep Backup</span>
            </div>
          </div>
        </div>
      </footer>

      <AnimatePresence>
        {lightboxShot && (
          <motion.div
            className="lightbox-backdrop"
            role="dialog"
            aria-modal="true"
            aria-label={lightboxShot.label}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={() => setLightboxShotId(null)}
          >
            <motion.div
              className="lightbox-dialog"
              initial={{ opacity: 0, scale: 0.97 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.98 }}
              transition={spring}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="lightbox-bar">
                <strong>{lightboxShot.label}</strong>
                <button
                  type="button"
                  className="hairline-btn"
                  aria-label="Close preview"
                  onClick={() => setLightboxShotId(null)}
                >
                  <CloseIcon size={18} />
                </button>
              </div>
              <div className="lightbox-body">
                <img src={lightboxShot.src} alt={lightboxShot.alt} width={1360} height={900} />
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
