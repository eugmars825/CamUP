import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { PipelineDiagram } from "./components/PipelineDiagram";
import {
  ArrowRightIcon,
  CameraDockIcon,
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  CopyIcon,
  DownloadIcon,
  ExpandIcon,
  GitHubIcon,
  LayersIcon,
  MenuIcon,
  MoonIcon,
  PlusIcon,
  SunIcon,
} from "./components/Icons";

type Theme = "dark" | "light";
type Material = "acrylic" | "mica" | "solid";

const spring = { type: "spring" as const, stiffness: 450, damping: 36, mass: 0.8 };

const MATERIALS: Array<{ id: Material; label: string; desc: string }> = [
  { id: "acrylic", label: "Acrylic", desc: "Frosted translucent glass" },
  { id: "mica", label: "Mica", desc: "Soft wallpaper-tinted glass" },
  { id: "solid", label: "Solid", desc: "Opaque high-contrast surface" },
];

const SHOTS = [
  {
    id: "dock",
    label: "Live Dock",
    src: "./media/01-live-dock-dark.png",
    alt: "CamUP Live Dock in Darkroom Acrylic Mode showing live USB camera detection for Insta360 X4 and DJI Osmo Action 5 Pro",
    caption: "Live Dock (Darkroom Acrylic): detects plugged-in Insta360 and DJI Action volumes with real frosted Windows 11 glass chrome.",
  },
  {
    id: "dest",
    label: "Destinations",
    src: "./media/02-destinations.png",
    alt: "CamUP Destinations view in Darkroom Acrylic Mode showing multi-target backup fan-out across clouds and NAS",
    caption: "Destinations (Darkroom Acrylic): multi-target fan-out across Google Drive, Studio NAS, and Cloudflare R2 with inline checks.",
  },
  {
    id: "history",
    label: "Backup History",
    src: "./media/03-backup-history.png",
    alt: "CamUP Backup History view in Darkroom Acrylic Mode with searchable SQLite deduplication ledger",
    caption: "Backup History (Darkroom Acrylic): searchable SQLite deduplication ledger tracking verified SHA-256 hashes and CSV export.",
  },
  {
    id: "rules",
    label: "Rules (Daylight)",
    src: "./media/04-rules-daylight.png",
    alt: "CamUP Rules and System in Daylight Acrylic Mode showing folder organization templates and appearance controls",
    caption: "Rules & System (Daylight Acrylic): folder templates with live path preview, proxy/RAW toggles, concurrency, and glass controls.",
  },
];

const CAMERAS = [
  { id: "insta360", label: "Insta360", sampleDir: "Camera01", file: "VID_20261226_091500_00_014.insv", size: "4.28 GB" },
  { id: "dji", label: "DJI Action", sampleDir: "DJI_001", file: "DJI_20261225184210_0012_D.MP4", size: "2.15 GB" },
  { id: "dcim", label: "Generic DCIM", sampleDir: "100MEDIA", file: "DSC04819.ARW", size: "48.2 MB" },
];

const TEMPLATES = [
  { id: "cam-date", label: "Camera / Date", build: (cam: string, file: string) => `CamUP/${cam}/2026-12-26/${file}` },
  { id: "date-cam", label: "Date / Camera", build: (cam: string, file: string) => `CamUP/2026-12-26/${cam}/${file}` },
  { id: "flat", label: "Shoot Flat", build: (_cam: string, file: string) => `CamUP/2026-12-26/${file}` },
];

const TARGET_CHIPS = [
  { name: "Google Drive", role: "OAuth + rclone", status: "Active" },
  { name: "Insta360+ Cloud", role: "Staging bridge", status: "Ready" },
  { name: "OneDrive & S3", role: "40+ rclone remotes", status: "Supported" },
  { name: "Cloudflare R2", role: "S3-compatible", status: "Supported" },
  { name: "Studio NAS / SMB", role: "Direct copy", status: "Local" },
];

const FOOTPRINT_BARS = [
  { label: "macOS arm64", size: "48.3 MB", pct: "60.3%", primary: true },
  { label: "macOS x86_64", size: "63.4 MB", pct: "79.2%", primary: false },
  { label: "Windows x64", size: "80.1 MB", pct: "100%", primary: false },
  { label: "SQLite ledger", size: "< 1 MB", pct: "4%", primary: false },
];

const FAQ_ITEMS = [
  {
    q: "Does CamUP delete files from my SD card?",
    a: "No. CamUP uses a strict copy-and-keep model. Originals remain untouched on your camera card or Insta360+ Cloud library even after verification completes.",
  },
  {
    q: "Which cameras are supported out of the box?",
    a: "Insta360 (including paired _00_.insv, _10_.insv, and .lrv files), DJI Action (.MP4, .LRF, .SRT, .DNG), and generic DCIM volumes mounted over USB or SD card readers.",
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
    q: "Why does Windows 11 show real Acrylic and Mica glass?",
    a: "CamUP pairs a WebView2 desktop shell with native Windows 11 DWM backdrop attributes and borderless custom chrome so Acrylic, Mica, Mica Alt, and Solid modes respond to your real wallpaper.",
  },
  {
    q: "Is CamUP free and open source?",
    a: "Yes. Source code and prebuilt v0.3.0 releases are published on GitHub under the MITNC-1.0 license (MIT-style terms excluding Anthropic, PBC) with zero telemetry or account wall.",
  },
];

const ENV_TAGS = [
  "Windows 11 Acrylic",
  "Windows x64",
  "macOS Apple Silicon",
  "macOS Intel",
  "Insta360",
  "DJI Action",
  "rclone",
  "SQLite WAL",
];

const RELEASES = {
  windows: {
    label: "Windows x64",
    primaryUrl: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-windows-x64.zip",
    files: [
      {
        name: "CamUP-v0.3.0-windows-x64.zip",
        meta: "80.1 MB | Extract and launch CamUP\\CamUP.exe (Windows 11 Acrylic/Mica + WebView2)",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-windows-x64.zip",
      },
      {
        name: "SHA256SUMS-windows-x64.txt",
        meta: "SHA-256 verification checksum for Windows archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/SHA256SUMS-windows-x64.txt",
      },
    ],
    cmd: `python -m pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
python -m backend.main --mode app`,
  },
  arm64: {
    label: "macOS arm64",
    primaryUrl: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-macos-arm64.zip",
    files: [
      {
        name: "CamUP-v0.3.0-macos-arm64.zip",
        meta: "48.3 MB | Apple Silicon bundle with native rclone, instapi360, uv, and prebuilt UI",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-macos-arm64.zip",
      },
      {
        name: "SHA256SUMS-macos-arm64.txt",
        meta: "SHA-256 verification checksum for Apple Silicon archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/SHA256SUMS-macos-arm64.txt",
      },
    ],
    cmd: `# Double-click Install_CamUP.command, or:
xattr -cr /Applications/CamUP.app
# Build from source:
python -B build_mac.py`,
  },
  x64mac: {
    label: "macOS x86_64",
    primaryUrl: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-macos-x86_64.zip",
    files: [
      {
        name: "CamUP-v0.3.0-macos-x86_64.zip",
        meta: "63.4 MB | Intel macOS bundle with native rclone, instapi360, and uv",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/CamUP-v0.3.0-macos-x86_64.zip",
      },
      {
        name: "SHA256SUMS-macos-x86_64.txt",
        meta: "SHA-256 verification checksum for Intel macOS archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.3.0/SHA256SUMS-macos-x86_64.txt",
      },
    ],
    cmd: `xattr -cr /Applications/CamUP.app
python -m pip install -r requirements.txt pyinstaller httpx
python -B build_mac.py`,
  },
};

export function App() {
  const [theme, setTheme] = useState<Theme>(() =>
    typeof document !== "undefined" && document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark"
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
  const [shotId, setShotId] = useState(SHOTS[0].id);
  const [cameraId, setCameraId] = useState(CAMERAS[0].id);
  const [tplId, setTplId] = useState(TEMPLATES[0].id);
  const [osKey, setOsKey] = useState<keyof typeof RELEASES>("windows");
  const [lightboxShotId, setLightboxShotId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const menuRef = useRef<HTMLButtonElement>(null);
  const matMenuRef = useRef<HTMLDivElement>(null);
  const matTriggerRef = useRef<HTMLButtonElement>(null);

  const shot = SHOTS.find((s) => s.id === shotId) ?? SHOTS[0];
  const heroShot = theme === "light" ? SHOTS[3] : SHOTS[0];
  const lightboxShot = lightboxShotId ? SHOTS.find((s) => s.id === lightboxShotId) ?? shot : null;
  const camera = CAMERAS.find((c) => c.id === cameraId) ?? CAMERAS[0];
  const tpl = TEMPLATES.find((t) => t.id === tplId) ?? TEMPLATES[0];
  const activeMat = MATERIALS.find((m) => m.id === material) ?? MATERIALS[0];
  const previewPath = tpl.build(camera.label.replace(/\s+/g, "_"), camera.file);
  const activeRelease = RELEASES[osKey];

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("camup-site-theme", theme); } catch {}
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute("data-material", material);
    try { localStorage.setItem("camup-site-material", material); } catch {}
  }, [material]);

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

  return (
    <div className="page-shell">
      <div className="site-ambient" aria-hidden="true" />
      <a className="skip-link" href="#main-content">Skip to main content</a>

      <header id="top" className="hero-shell">
        <div className="hero-card">
          <span className="hero-backdrop" aria-hidden="true" />
          <nav className="hero-nav" aria-label="Primary navigation">
            <a href="#top" className="brand-link">
              <span className="brand-icon-box"><CameraDockIcon size={18} /></span>
              <span className="brand-name">CamUP</span>
            </a>

            <div className="desktop-nav">
              <a className="nav-link" href="#features">Features</a>
              <a className="nav-link" href="#rules">Path Rules</a>
              <a className="nav-link" href="#why">Why CamUP</a>
              <a className="nav-link" href="#questions">Questions</a>
            </div>

            <div className="header-actions">
              <div className="material-menu" ref={matMenuRef} onKeyDown={handleMatKeyDown}>
                <button
                  ref={matTriggerRef}
                  type="button"
                  className={`material-trigger${matOpen ? " open" : ""}`}
                  aria-haspopup="listbox"
                  aria-expanded={matOpen}
                  aria-label={`Surface material: ${activeMat.label}`}
                  data-material-trigger
                  onClick={handleMatToggle}
                >
                  <LayersIcon size={17} />
                  <span className="material-label">{activeMat.label}</span>
                  <span className="material-chevron"><ChevronDownIcon size={15} /></span>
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
                        {selected ? <span className="material-check"><CheckIcon size={16} /></span> : null}
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="button"
                className="ctrl-btn"
                data-theme-toggle
                aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
                onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              >
                {theme === "dark" ? <SunIcon size={17} /> : <MoonIcon size={17} />}
                <span className="theme-label">{theme === "dark" ? "Daylight" : "Darkroom"}</span>
              </button>

              <a className="btn-pill-primary nav-dl-btn" href="#downloads">Download</a>

              <button
                ref={menuRef}
                type="button"
                className="ctrl-btn mobile-menu-btn"
                data-mobile-menu
                aria-label="Toggle navigation menu"
                aria-expanded={mobileOpen}
                onClick={() => setMobileOpen((o) => !o)}
              >
                {mobileOpen ? <CloseIcon size={20} /> : <MenuIcon size={20} />}
              </button>
            </div>
          </nav>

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
                <a href="#features" onClick={() => setMobileOpen(false)}>Features</a>
                <a href="#rules" onClick={() => setMobileOpen(false)}>Path Rules</a>
                <a href="#why" onClick={() => setMobileOpen(false)}>Why CamUP</a>
                <a href="#questions" onClick={() => setMobileOpen(false)}>Questions</a>
                <a href="https://github.com/eugmars825/CamUP" onClick={() => setMobileOpen(false)}>GitHub</a>
                <a href="#downloads" onClick={() => setMobileOpen(false)}>Download v0.3.0</a>
              </motion.nav>
            )}
          </AnimatePresence>

          <div className="hero-text">
            <h1 className="hero-title">Plug in. Backed up.</h1>
            <p className="hero-lede">
              Automatic USB and cloud backup for Insta360, DJI Action, and DCIM cameras.
            </p>
            <div className="hero-actions">
              <a className="btn-pill-primary" href="#downloads">
                <DownloadIcon size={17} />
                <span>Download v0.3.0</span>
              </a>
              <a className="hero-ghost-link" href="https://github.com/eugmars825/CamUP">
                <span>View on GitHub</span>
                <ArrowRightIcon size={16} />
              </a>
            </div>
          </div>

          <div className="hero-stage-clip">
            <button
              type="button"
              className="hero-screen-btn"
              data-open-hero-lightbox
              aria-label={`Inspect ${heroShot.label} screenshot full size`}
              onClick={() => setLightboxShotId(heroShot.id)}
            >
              <img
                src={heroShot.src}
                alt={heroShot.alt}
                width={1360}
                height={900}
                fetchPriority="high"
                className="hero-screen-img"
              />
            </button>
          </div>
        </div>
      </header>

      <main id="main-content">
        <section id="features" className="intro-section">
          <div className="intro-inner">
            <span className="intro-eyebrow">Introducing CamUP v0.3.0</span>
            <p className="intro-lead">
              Your camera cards, backed up the moment you plug in. A local Windows and macOS desktop app with real Acrylic glass,{" "}
              <span className="intro-muted">that keeps every original untouched on your SD card.</span>
            </p>
          </div>
        </section>

        <section id="console" className="showcase-section">
          <div className="zz-container">
            <div className="centered-head">
              <h2 className="section-title">Every camera dock, in one glass console.</h2>
              <p className="section-desc">
                Switch between Live Dock, Destinations, Backup History, and Rules without leaving your desk.
              </p>
            </div>

            <div className="stage-dusk">
              <div className="stage-tabs-wrap">
                <div className="tab-track" role="tablist" aria-label="CamUP screenshots">
                  {SHOTS.map((s) => {
                    const sel = s.id === shot.id;
                    return (
                      <button
                        key={s.id}
                        type="button"
                        role="tab"
                        aria-selected={sel}
                        className="tab-btn"
                        onClick={() => setShotId(s.id)}
                      >
                        {sel && <motion.span layoutId="camup-shot-pill" className="tab-pill" transition={spring} />}
                        <span className="tab-label">{s.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="button"
                className="stage-screen-btn"
                data-open-lightbox
                aria-label={`Inspect ${shot.label} full size`}
                onClick={() => setLightboxShotId(shot.id)}
              >
                <AnimatePresence mode="wait">
                  <motion.img
                    key={shot.id}
                    src={shot.src}
                    alt={shot.alt}
                    width={1360}
                    height={900}
                    className="stage-screen-img"
                    initial={{ opacity: 0.9 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0.9 }}
                    transition={{ duration: 0.16 }}
                  />
                </AnimatePresence>
              </button>

              <div className="stage-foot">
                <p className="stage-caption">{shot.caption}</p>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setLightboxShotId(shot.id)}
                >
                  <ExpandIcon size={16} />
                  <span>Full Size</span>
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="trio-section" aria-label="Core capabilities">
          <div className="zz-container">
            <div className="trio-grid">
              <article className="trio-card">
                <button
                  type="button"
                  className="trio-media well-amber"
                  aria-label="Inspect Auto USB detection screenshot"
                  onClick={() => setLightboxShotId("dock")}
                >
                  <img
                    src="./media/01-live-dock-dark.png"
                    alt="CamUP Live Dock detecting connected USB cameras"
                    width={1360}
                    height={900}
                    className="trio-crop crop-dock"
                  />
                </button>
                <h3 className="trio-title">Auto USB detection</h3>
                <p className="trio-desc">Watches Insta360, DJI Action, and DCIM mounts live on Windows and macOS.</p>
              </article>

              <article className="trio-card">
                <button
                  type="button"
                  className="trio-media well-dusk"
                  aria-label="Inspect Acrylic, Mica, and Solid glass controls screenshot"
                  onClick={() => setLightboxShotId("rules")}
                >
                  <img
                    src="./media/04-rules-daylight.png"
                    alt="CamUP Daylight Acrylic rules and glass material controls"
                    width={1360}
                    height={900}
                    className="trio-crop crop-rules"
                  />
                </button>
                <h3 className="trio-title">Real Acrylic, Mica &amp; Solid glass</h3>
                <p className="trio-desc">Native Windows 11 DWM backdrop switcher with borderless custom chrome.</p>
              </article>

              <article className="trio-card">
                <button
                  type="button"
                  className="trio-media well-slate"
                  aria-label="Inspect Multi-cloud and NAS destinations screenshot"
                  onClick={() => setLightboxShotId("dest")}
                >
                  <img
                    src="./media/02-destinations.png"
                    alt="CamUP Destinations fan-out configuration"
                    width={1360}
                    height={900}
                    className="trio-crop crop-dest"
                  />
                </button>
                <h3 className="trio-title">Multi-cloud &amp; NAS fan-out</h3>
                <p className="trio-desc">Push one shoot to Google Drive, OneDrive, S3, R2, and local NAS at once.</p>
              </article>
            </div>
          </div>
        </section>

        <section id="rules" className="bento-section">
          <div className="zz-container">
            <div className="centered-head">
              <h2 className="section-title">Built for real camera workflows.</h2>
            </div>

            <div className="bento-row-1">
              <article className="tile">
                <div className="tile-well well-rules">
                  <div className="previewer-controls">
                    <div className="previewer-group">
                      <span className="ctrl-group-label">CAMERA VOLUME</span>
                      <div className="tab-track" role="tablist" aria-label="Camera source">
                        {CAMERAS.map((c) => {
                          const sel = c.id === camera.id;
                          return (
                            <button
                              key={c.id}
                              type="button"
                              role="tab"
                              aria-selected={sel}
                              className="tab-btn"
                              onClick={() => setCameraId(c.id)}
                            >
                              {sel && <motion.span layoutId="camup-cam-pill" className="tab-pill" transition={spring} />}
                              <span className="tab-label">{c.label}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>

                    <div className="previewer-group">
                      <span className="ctrl-group-label">DESTINATION TEMPLATE</span>
                      <div className="tab-track" role="tablist" aria-label="Folder template">
                        {TEMPLATES.map((t) => {
                          const sel = t.id === tpl.id;
                          return (
                            <button
                              key={t.id}
                              type="button"
                              role="tab"
                              aria-selected={sel}
                              className="tab-btn"
                              onClick={() => setTplId(t.id)}
                            >
                              {sel && <motion.span layoutId="camup-tpl-pill" className="tab-pill" transition={spring} />}
                              <span className="tab-label">{t.label}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  <div className="path-output-box">
                    <p className="path-mono tabular-nums">{previewPath}</p>
                    <button
                      type="button"
                      className="ctrl-btn"
                      data-copy-btn
                      onClick={() => copyText("path", previewPath)}
                    >
                      {copiedKey === "path" ? <CheckIcon size={16} /> : <CopyIcon size={16} />}
                      <span>{copiedKey === "path" ? "Copied" : "Copy path"}</span>
                    </button>
                  </div>
                  <p className="path-note tabular-nums">
                    Sample source: DCIM/{camera.sampleDir}/{camera.file} ({camera.size} example). Originals stay untouched.
                  </p>
                </div>
                <div className="tile-meta">
                  <h3 className="tile-title">Folder organization templates</h3>
                  <p className="tile-desc">Preserves exact paired .insv, .lrv, .LRF, .SRT, and .DNG filenames for stitching.</p>
                </div>
              </article>

              <article className="tile">
                <div className="tile-well well-amber well-targets">
                  <div className="target-stack">
                    {TARGET_CHIPS.map((t) => (
                      <div key={t.name} className="target-chip">
                        <div className="target-chip-copy">
                          <span className="target-chip-name">{t.name}</span>
                          <span className="target-chip-role">{t.role}</span>
                        </div>
                        <span className="target-chip-badge">{t.status}</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="tile-meta">
                  <h3 className="tile-title">Any cloud or local drive</h3>
                  <p className="tile-desc">Powered by bundled rclone plus native Insta360+ Cloud staging.</p>
                </div>
              </article>
            </div>

            <div className="bento-row-2">
              <article className="tile">
                <div className="tile-well well-pipeline">
                  <PipelineDiagram />
                </div>
                <div className="tile-meta">
                  <h3 className="tile-title">Copy-and-keep verification</h3>
                  <p className="tile-desc">SQLite WAL SHA-256 ledger prevents duplicates and never deletes originals.</p>
                </div>
              </article>

              <article className="tile">
                <button
                  type="button"
                  className="tile-well well-slate tile-media-btn"
                  aria-label="Inspect Backup History screenshot full size"
                  onClick={() => setLightboxShotId("history")}
                >
                  <img
                    src="./media/03-backup-history.png"
                    alt="CamUP Backup History SQLite ledger with CSV export"
                    width={1360}
                    height={900}
                    className="tile-screen-img"
                  />
                </button>
                <div className="tile-meta">
                  <h3 className="tile-title">Auditable backup history</h3>
                  <p className="tile-desc">Search every verified transfer by clip name, camera, or hash and export CSV.</p>
                </div>
              </article>
            </div>

            <ul className="specs-strip">
              <li>
                <strong>Copy-and-keep safety</strong>
                <span>Originals stay untouched on SD</span>
              </li>
              <li>
                <strong>Paired sidecar support</strong>
                <span>.insv, .lrv, .LRF, .SRT, .DNG</span>
              </li>
              <li>
                <strong>Quiet tray auto-start</strong>
                <span>Runs silently on USB plug-in</span>
              </li>
              <li>
                <strong>Transfer safeguards</strong>
                <span>Bandwidth caps &amp; daily-limit guard</span>
              </li>
            </ul>
          </div>
        </section>

        <section className="weight-section">
          <div className="zz-container">
            <div className="weight-grid">
              <div className="weight-copy">
                <h2 className="weight-title">Portable binaries.<br />Zero cloud lock-in.</h2>
                <p className="weight-desc">
                  Every v0.3.0 release bundles rclone, instapi360, and the prebuilt webview UI into one SHA-256 verified archive.
                </p>
                <p className="weight-note">Measured CamUP v0.3.0 GitHub Release archive sizes.</p>
              </div>

              <div className="weight-bars tabular-nums" role="list" aria-label="CamUP v0.3.0 archive sizes">
                {FOOTPRINT_BARS.map((row) => (
                  <div key={row.label} className="weight-row" role="listitem">
                    <span className={`weight-label${row.primary ? " is-primary" : ""}`}>{row.label}</span>
                    <div className="weight-track" aria-hidden="true">
                      <span
                        className={`weight-fill${row.primary ? " is-primary" : ""}`}
                        style={{ width: row.pct }}
                      />
                    </div>
                    <span className={`weight-size${row.primary ? " is-primary" : ""}`}>{row.size}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className="duo-section">
          <div className="zz-container">
            <div className="duo-grid">
              <div className="duo-col">
                <h2 className="sub-title">Insta360+ Cloud bridge</h2>
                <p className="sub-desc">
                  Download clips from your Insta360+ Cloud library through portable staging straight into Google Drive or your NAS, with Base64-to-hex MD5 verification and resumable skipping.
                </p>
              </div>
              <div className="duo-col">
                <h2 className="sub-title">Local-first by design</h2>
                <p className="sub-desc">
                  CamUP runs entirely on your machine with no telemetry, no account wall, and no intermediary server. Transfers move directly from your camera to your configured destinations.{" "}
                  <a className="inline-link" href="https://github.com/eugmars825/CamUP">Inspect source on GitHub</a>.
                </p>
              </div>
            </div>
          </div>
        </section>

        <section id="why" className="story-section">
          <div className="zz-container">
            <div className="story-grid">
              <div className="letter-col">
                <h2 className="sub-title">Why CamUP</h2>
                <p className="letter-body">
                  Action cameras scatter shoots across paired lens videos, low-res proxies, subtitle telemetry, and nested DCIM folders. Dragging files by hand wastes time and breaks stitching when a sidecar clip gets left behind or overwritten.
                </p>
                <p className="letter-body">
                  CamUP turns plug-in into a repeatable local routine: detect the mounted volume, organize paths cleanly, verify every byte in SQLite before uploading over rclone, and leave every original intact on the card.
                </p>
                <p className="letter-foot">
                  Found a bug or want to test another camera?{" "}
                  <a className="inline-link" href="https://github.com/eugmars825/CamUP/issues">Open an issue on GitHub</a>.
                </p>
              </div>

              <div id="questions" className="faq-col">
                <h2 className="sub-title">Questions</h2>
                <div className="faq-list">
                  {FAQ_ITEMS.map((item) => (
                    <details key={item.q} className="faq-item">
                      <summary className="faq-summary">
                        <span>{item.q}</span>
                        <span className="faq-plus" aria-hidden="true"><PlusIcon size={16} /></span>
                      </summary>
                      <p className="faq-answer">{item.a}</p>
                    </details>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        <section id="downloads" className="pitch-section">
          <div className="zz-container">
            <div className="pitch-card">
              <div className="pitch-head">
                <h2 className="pitch-title">Get CamUP v0.3.0</h2>
                <p className="pitch-sub">Free. Local-first. Portable archives for Windows and macOS.</p>
                <div className="pitch-actions">
                  <a className="btn-pill-primary" href={activeRelease.primaryUrl}>
                    <DownloadIcon size={17} />
                    <span>Download {activeRelease.label}</span>
                  </a>
                  <a
                    className="btn-circle-glass"
                    href="https://github.com/eugmars825/CamUP/releases/tag/v0.3.0"
                    aria-label="CamUP v0.3.0 on GitHub"
                  >
                    <GitHubIcon size={18} />
                  </a>
                </div>
                <p className="pitch-meta">Windows 10/11 x64 (WebView2) and macOS 13+ (Apple Silicon &amp; Intel).</p>
              </div>

              <div className="pitch-drawer">
                <div className="pitch-tabs-wrap">
                  <div className="tab-track" role="tablist" aria-label="Operating system downloads">
                    {(Object.keys(RELEASES) as Array<keyof typeof RELEASES>).map((key) => {
                      const sel = key === osKey;
                      return (
                        <button
                          key={key}
                          type="button"
                          role="tab"
                          aria-selected={sel}
                          className="tab-btn"
                          onClick={() => setOsKey(key)}
                        >
                          {sel && <motion.span layoutId="camup-os-pill" className="tab-pill" transition={spring} />}
                          <span className="tab-label">{RELEASES[key].label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="pitch-downloads-grid">
                  <div className="dl-list">
                    {activeRelease.files.map((f) => (
                      <div key={f.name} className="dl-item">
                        <div className="dl-info">
                          <div className="dl-file">{f.name}</div>
                          <div className="dl-sub tabular-nums">{f.meta}</div>
                        </div>
                        <a className="btn-secondary" href={f.url}>
                          <DownloadIcon size={16} />
                          <span>Download</span>
                        </a>
                      </div>
                    ))}
                  </div>

                  <div className="code-panel">
                    <div className="code-head">
                      <span>{activeRelease.label} Setup</span>
                      <button
                        type="button"
                        className="ctrl-btn"
                        data-copy-cmd
                        onClick={() => copyText("cmd", activeRelease.cmd)}
                      >
                        {copiedKey === "cmd" ? <CheckIcon size={16} /> : <CopyIcon size={16} />}
                        <span>{copiedKey === "cmd" ? "Copied" : "Copy"}</span>
                      </button>
                    </div>
                    <pre className="code-body"><code>{activeRelease.cmd}</code></pre>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <div className="zz-container">
          <div className="footer-top">
            <div className="footer-brand-col">
              <a href="#top" className="brand-link footer-brand-link">
                <span className="brand-icon-box brand-icon-sm"><CameraDockIcon size={15} /></span>
                <span className="brand-name">CamUP</span>
              </a>
              <p className="footer-tagline">Automatic USB and cloud backup for action cameras.</p>
            </div>

            <div className="footer-col">
              <h3 className="footer-heading">CamUP</h3>
              <a href="#features">Features</a>
              <a href="#rules">Path Rules</a>
              <a href="#downloads">Downloads</a>
              <a href="#questions">Questions</a>
            </div>

            <div className="footer-col">
              <h3 className="footer-heading">Source</h3>
              <a href="https://github.com/eugmars825/CamUP">GitHub</a>
              <a href="https://github.com/eugmars825/CamUP/releases/tag/v0.3.0">v0.3.0 Release</a>
              <a href="https://github.com/eugmars825/CamUP/blob/main/DESIGN.md">DESIGN.md</a>
              <a href="https://github.com/eugmars825/CamUP/blob/main/LICENSE">MITNC-1.0 License</a>
            </div>

            <div className="footer-col">
              <h3 className="footer-heading">Links</h3>
              <a href="https://eugmars825.github.io/">All Projects</a>
              <a href="https://github.com/eugmars825/CamUP/issues">Report a bug</a>
              <a href="https://eugmars825.github.io/robots.txt">robots.txt</a>
            </div>
          </div>

          <div className="footer-tags" aria-label="Supported environments">
            {ENV_TAGS.map((tag) => (
              <span key={tag} className="footer-tag">{tag}</span>
            ))}
          </div>

          <div className="footer-fine">
            CamUP v0.3.0 | Licensed under MITNC-1.0 (MIT-style terms excluding Anthropic, PBC).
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
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.97 }}
              transition={spring}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="lightbox-bar">
                <strong>{lightboxShot.label}</strong>
                <button
                  type="button"
                  className="ctrl-btn"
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
