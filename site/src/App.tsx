import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { HeroCanvas } from "./components/HeroCanvas";
import { PipelineDiagram } from "./components/PipelineDiagram";
import {
  CameraDockIcon,
  CheckIcon,
  CloseIcon,
  CopyIcon,
  DownloadIcon,
  ExpandIcon,
  MenuIcon,
  MoonIcon,
  SunIcon,
} from "./components/Icons";

type Theme = "dark" | "light";
const spring = { type: "spring" as const, stiffness: 450, damping: 36, mass: 0.8 };

const SHOTS = [
  {
    id: "dock",
    label: "Live Dock (Dark)",
    src: "./media/01-live-dock-dark.png",
    alt: "CamUP Live Dock in Darkroom Mode showing automatic USB camera detection for Insta360 and DJI Action",
    caption: "Live Dock (Darkroom Mode): detects plugged-in Insta360 and DJI Action volumes with clip-group details and recent verified runs.",
  },
  {
    id: "dest",
    label: "Destinations",
    src: "./media/02-destinations.png",
    alt: "CamUP Destinations view showing multi-target backup fan-out across clouds and local folders",
    caption: "Multi-target fan-out combining Google Drive, OneDrive, Dropbox, S3/R2, Backblaze B2, SFTP, WebDAV, and local or NAS folders.",
  },
  {
    id: "history",
    label: "Backup History",
    src: "./media/03-backup-history.png",
    alt: "CamUP Backup History view with searchable SQLite deduplication ledger",
    caption: "Searchable SQLite deduplication ledger tracking verified SHA-256 fast-hashes, capture dates, remote paths, and CSV export.",
  },
  {
    id: "rules",
    label: "Rules (Daylight)",
    src: "./media/04-rules-daylight.png",
    alt: "CamUP Rules and System in Daylight Mode showing folder organization templates",
    caption: "Rules & System (Daylight Mode): folder templates with live path preview, proxy/RAW sidecar filters, concurrency, and tray startup.",
  },
];

const CAMERAS = [
  { id: "insta360", label: "Insta360", sampleDir: "Camera01", file: "VID_20261222_164512_00_004.insv", size: "4.18 GB" },
  { id: "dji", label: "DJI Action", sampleDir: "DJI_001", file: "DJI_20261222164512_0014_D.MP4", size: "2.64 GB" },
  { id: "dcim", label: "Generic DCIM", sampleDir: "100MEDIA", file: "DSC04819.ARW", size: "48.2 MB" },
];

const TEMPLATES = [
  { id: "date-cam", label: "Date / Camera", build: (cam: string, file: string) => `CamUP/2026/2026-12-22/${cam}/${file}` },
  { id: "cam-ym", label: "Camera / Year-Month", build: (cam: string, file: string) => `CamUP/${cam}/2026-12/${file}` },
  { id: "flat", label: "Shoot Flat", build: (_cam: string, file: string) => `CamUP/2026-12-22/${file}` },
];

const RELEASES = {
  windows: {
    label: "Windows x64",
    files: [
      {
        name: "CamUP-v0.2.0-windows-x64.zip",
        meta: "80.1 MB | Extract and launch CamUP\\CamUP.exe (requires WebView2 Runtime)",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/CamUP-v0.2.0-windows-x64.zip",
      },
      {
        name: "SHA256SUMS-windows-x64.txt",
        meta: "SHA-256 verification checksum for Windows archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/SHA256SUMS-windows-x64.txt",
      },
    ],
    cmd: `python -m pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
python -m backend.main --mode app`,
  },
  arm64: {
    label: "macOS arm64",
    files: [
      {
        name: "CamUP-v0.2.0-macos-arm64.zip",
        meta: "48.3 MB | Apple Silicon bundle with rclone, instapi360, uv, and prebuilt UI",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/CamUP-v0.2.0-macos-arm64.zip",
      },
      {
        name: "SHA256SUMS-macos-arm64.txt",
        meta: "SHA-256 verification checksum for Apple Silicon archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/SHA256SUMS-macos-arm64.txt",
      },
    ],
    cmd: `# Double-click Install_CamUP.command, or:
xattr -cr /Applications/CamUP.app
# Build from source:
python -B build_mac.py`,
  },
  x64mac: {
    label: "macOS x86_64",
    files: [
      {
        name: "CamUP-v0.2.0-macos-x86_64.zip",
        meta: "53.7 MB | Intel macOS bundle with native rclone, instapi360, and uv",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/CamUP-v0.2.0-macos-x86_64.zip",
      },
      {
        name: "SHA256SUMS-macos-x86_64.txt",
        meta: "SHA-256 verification checksum for Intel macOS archive",
        url: "https://github.com/eugmars825/CamUP/releases/download/v0.2.0/SHA256SUMS-macos-x86_64.txt",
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
  const [mobileOpen, setMobileOpen] = useState(false);
  const [shotId, setShotId] = useState(SHOTS[0].id);
  const [cameraId, setCameraId] = useState(CAMERAS[0].id);
  const [tplId, setTplId] = useState(TEMPLATES[0].id);
  const [osKey, setOsKey] = useState<keyof typeof RELEASES>("windows");
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const menuRef = useRef<HTMLButtonElement>(null);

  const shot = SHOTS.find((s) => s.id === shotId) ?? SHOTS[0];
  const camera = CAMERAS.find((c) => c.id === cameraId) ?? CAMERAS[0];
  const tpl = TEMPLATES.find((t) => t.id === tplId) ?? TEMPLATES[0];
  const previewPath = tpl.build(camera.label.replace(/\s+/g, "_"), camera.file);
  const activeRelease = RELEASES[osKey];

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("camup-site-theme", theme); } catch {}
  }, [theme]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (lightboxOpen) setLightboxOpen(false);
        if (mobileOpen) { setMobileOpen(false); menuRef.current?.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lightboxOpen, mobileOpen]);

  const copyText = async (key: string, value: string) => {
    try { await navigator.clipboard.writeText(value); } catch {}
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1800);
  };

  return (
    <>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <header className="site-header">
        <div className="f2-container header-inner">
          <a href="#top" className="brand-link">
            <span className="brand-icon-box"><CameraDockIcon size={18} /></span>
            <span>CamUP</span>
          </a>

          <nav className="desktop-nav" aria-label="Primary navigation">
            <a className="nav-link" href="#previewer">Path Rules</a>
            <a className="nav-link" href="#console">Console Views</a>
            <a className="nav-link" href="#downloads">Downloads</a>
          </nav>

          <div className="header-actions">
            <button
              type="button"
              className="ctrl-btn"
              data-theme-toggle
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            >
              {theme === "dark" ? <SunIcon size={18} /> : <MoonIcon size={18} />}
              <span className="theme-label">{theme === "dark" ? "Daylight" : "Darkroom"}</span>
            </button>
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
        </div>
        <AnimatePresence>
          {mobileOpen && (
            <motion.nav className="mobile-drawer" aria-label="Mobile navigation" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}>
              <a href="#previewer" onClick={() => setMobileOpen(false)}>Path Rules</a>
              <a href="#console" onClick={() => setMobileOpen(false)}>Console Views</a>
              <a href="#downloads" onClick={() => setMobileOpen(false)}>Downloads</a>
            </motion.nav>
          )}
        </AnimatePresence>
      </header>

      <main id="main-content">
        <section id="top" className="hero-section">
          <div className="f2-container f2-grid-12">
            <div className="hero-stage-col">
              <HeroCanvas theme={theme} />
            </div>
            <div className="hero-copy-col">
              <h1 className="hero-title">Automatic USB & cloud backup for action cameras</h1>
              <p className="hero-lede">
                Plug in an Insta360, DJI Action, or DCIM camera card and CamUP copies verified media to Google Drive, rclone clouds, and local NAS folders while keeping every original untouched.
              </p>
              <div className="hero-actions">
                <a className="btn-primary" href="https://github.com/eugmars825/CamUP/releases/tag/v0.2.0">
                  <DownloadIcon size={18} />
                  <span>Download CamUP v0.2.0</span>
                </a>
                <a className="btn-secondary" href="https://github.com/eugmars825/CamUP">View GitHub Repo</a>
              </div>
              <dl className="hero-specs tabular-nums">
                <div><dt>PLATFORMS</dt><dd>Win x64 / macOS</dd></div>
                <div><dt>DEDUPE</dt><dd>SQLite SHA-256</dd></div>
                <div><dt>LICENSE</dt><dd>MITNC-1.0</dd></div>
              </dl>
            </div>
          </div>
        </section>

        <section id="previewer" className="band band-alt">
          <div className="f2-container">
            <div className="section-head">
              <h2 className="section-title">Folder Organization & Deduplication Flow</h2>
              <p className="section-desc">
                Preview how CamUP normalizes sample filenames (illustrative layout examples) across supported camera types before uploading over rclone.
              </p>
            </div>

            <div className="previewer-card viewfinder-frame">
              <div className="previewer-controls">
                <div>
                  <span className="ctrl-group-label">CAMERA VOLUME</span>
                  <div className="tab-track" role="tablist" aria-label="Camera source">
                    {CAMERAS.map((c) => {
                      const sel = c.id === camera.id;
                      return (
                        <button key={c.id} type="button" role="tab" aria-selected={sel} className="tab-btn" onClick={() => setCameraId(c.id)}>
                          {sel && <motion.span layoutId="camup-cam-pill" className="tab-pill" transition={spring} />}
                          <span className="tab-label">{c.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <span className="ctrl-group-label">DESTINATION TEMPLATE</span>
                  <div className="tab-track" role="tablist" aria-label="Folder template">
                    {TEMPLATES.map((t) => {
                      const sel = t.id === tpl.id;
                      return (
                        <button key={t.id} type="button" role="tab" aria-selected={sel} className="tab-btn" onClick={() => setTplId(t.id)}>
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
                <button type="button" className="ctrl-btn" data-copy-btn onClick={() => copyText("path", previewPath)}>
                  {copiedKey === "path" ? <CheckIcon size={16} /> : <CopyIcon size={16} />}
                  <span>{copiedKey === "path" ? "Copied" : "Copy path"}</span>
                </button>
              </div>
              <p className="path-note tabular-nums">
                Sample source folder: DCIM/{camera.sampleDir}/{camera.file} ({camera.size} example file). Originals are never deleted.
              </p>
            </div>

            <PipelineDiagram />
          </div>
        </section>

        <section id="console" className="band">
          <div className="f2-container">
            <div className="section-head">
              <h2 className="section-title">Console Views (Darkroom & Daylight)</h2>
              <p className="section-desc">
                Actual screenshots from the CamUP desktop interface powered by pywebview (Edge WebView2 on Windows, WKWebView on macOS) and FastAPI.
              </p>
            </div>

            <div className="tab-track" role="tablist" aria-label="CamUP screenshots" style={{ marginBottom: "16px" }}>
              {SHOTS.map((s) => {
                const sel = s.id === shot.id;
                return (
                  <button key={s.id} type="button" role="tab" aria-selected={sel} className="tab-btn" onClick={() => setShotId(s.id)}>
                    {sel && <motion.span layoutId="camup-shot-pill" className="tab-pill" transition={spring} />}
                    <span className="tab-label">{s.label}</span>
                  </button>
                );
              })}
            </div>

            <div className="gallery-frame">
              <button type="button" className="gallery-img-btn" data-open-lightbox aria-label={`Inspect ${shot.label} full size`} onClick={() => setLightboxOpen(true)}>
                <AnimatePresence mode="wait">
                  <motion.img
                    key={shot.id}
                    src={shot.src}
                    alt={shot.alt}
                    width={1360}
                    height={900}
                    fetchPriority={shot.id === "dock" ? "high" : "auto"}
                    className="gallery-img"
                    initial={{ opacity: 0.3, filter: "blur(4px)" }}
                    animate={{ opacity: 1, filter: "blur(0px)" }}
                    exit={{ opacity: 0.3 }}
                    transition={{ duration: 0.2 }}
                  />
                </AnimatePresence>
              </button>
              <div className="gallery-foot">
                <p className="gallery-caption">{shot.caption}</p>
                <button type="button" className="btn-secondary" onClick={() => setLightboxOpen(true)}>
                  <ExpandIcon size={16} />
                  <span>Full Size</span>
                </button>
              </div>
            </div>
          </div>
        </section>

        <section id="downloads" className="band band-alt">
          <div className="f2-container">
            <div className="section-head">
              <h2 className="section-title">Download v0.2.0</h2>
              <p className="section-desc">
                Select your platform to grab prebuilt release archives with bundled rclone and instapi360 binaries plus matching SHA-256 checksum files.
              </p>
            </div>

            <div className="tab-track" role="tablist" aria-label="Operating system downloads" style={{ marginBottom: "24px" }}>
              {(Object.keys(RELEASES) as Array<keyof typeof RELEASES>).map((key) => {
                const sel = key === osKey;
                return (
                  <button key={key} type="button" role="tab" aria-selected={sel} className="tab-btn" onClick={() => setOsKey(key)}>
                    {sel && <motion.span layoutId="camup-os-pill" className="tab-pill" transition={spring} />}
                    <span className="tab-label">{RELEASES[key].label}</span>
                  </button>
                );
              })}
            </div>

            <div className="f2-grid-12">
              <div className="dl-panel-col">
                <div className="dl-card">
                  {activeRelease.files.map((f) => (
                    <div key={f.name} className="dl-item">
                      <div>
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
              </div>
              <div className="src-panel-col">
                <div className="code-panel">
                  <div className="code-head">
                    <span>{activeRelease.label} Setup</span>
                    <button type="button" className="ctrl-btn" onClick={() => copyText("cmd", activeRelease.cmd)}>
                      {copiedKey === "cmd" ? <CheckIcon size={16} /> : <CopyIcon size={16} />}
                      <span>{copiedKey === "cmd" ? "Copied" : "Copy"}</span>
                    </button>
                  </div>
                  <pre className="code-body"><code>{activeRelease.cmd}</code></pre>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <div className="f2-container footer-inner">
          <div>
            <strong>CamUP</strong> is licensed under{" "}
            <a className="inline-link" href="https://github.com/eugmars825/CamUP/blob/main/LICENSE">MITNC-1.0</a>{" "}
            (MIT-style terms excluding Anthropic, PBC). Crawlers are excluded via{" "}
            <a className="inline-link" href="https://eugmars825.github.io/robots.txt">robots.txt</a>.
          </div>
          <div className="footer-links">
            <a className="inline-link" href="https://eugmars825.github.io/">All Projects</a>
            <a className="inline-link" href="https://github.com/eugmars825/CamUP">GitHub Repo</a>
            <a className="inline-link" href="https://github.com/eugmars825/CamUP/blob/main/DESIGN.md">DESIGN.md</a>
          </div>
        </div>
      </footer>

      <AnimatePresence>
        {lightboxOpen && (
          <motion.div className="lightbox-backdrop" role="dialog" aria-modal="true" aria-label={shot.label} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setLightboxOpen(false)}>
            <motion.div className="lightbox-dialog" initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.97 }} transition={spring} onClick={(e) => e.stopPropagation()}>
              <div className="lightbox-bar">
                <strong>{shot.label}</strong>
                <button type="button" className="ctrl-btn" aria-label="Close preview" onClick={() => setLightboxOpen(false)}><CloseIcon size={18} /></button>
              </div>
              <div className="lightbox-body">
                <img src={shot.src} alt={shot.alt} width={1360} height={900} />
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
