import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { HeroCanvas } from "./components/HeroCanvas";
import { PipelineDiagram } from "./components/PipelineDiagram";
import {
  CameraDockIcon,
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  CopyIcon,
  DownloadIcon,
  ExpandIcon,
  LayersIcon,
  MenuIcon,
  MoonIcon,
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
    label: "Live Dock (Acrylic)",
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
    label: "Rules (Daylight Acrylic)",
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

const RELEASES = {
  windows: {
    label: "Windows x64",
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
  const [lightboxOpen, setLightboxOpen] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const menuRef = useRef<HTMLButtonElement>(null);
  const matMenuRef = useRef<HTMLDivElement>(null);
  const matTriggerRef = useRef<HTMLButtonElement>(null);

  const shot = SHOTS.find((s) => s.id === shotId) ?? SHOTS[0];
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
        if (lightboxOpen) setLightboxOpen(false);
        if (mobileOpen) { setMobileOpen(false); menuRef.current?.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lightboxOpen, mobileOpen, matOpen]);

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
    <>
      <div className="site-ambient" aria-hidden="true" />
      <a className="skip-link" href="#main-content">Skip to main content</a>

      <header className="site-header">
        <div className="f2-container header-inner">
          <a href="#top" className="brand-link">
            <span className="brand-icon-box"><CameraDockIcon size={18} /></span>
            <span className="brand-copy">
              <span className="brand-name">CamUP</span>
              <span className="brand-tagline">Auto camera backup</span>
            </span>
          </a>

          <nav className="desktop-nav" aria-label="Primary navigation">
            <a className="nav-link" href="#previewer">Path Rules</a>
            <a className="nav-link" href="#console">Console Views</a>
            <a className="nav-link" href="#downloads">Downloads</a>
          </nav>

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
              <span className="hero-eyebrow">
                <span className="hero-eyebrow-dot" aria-hidden="true" />
                <span>v0.3.0 | Windows 11 Acrylic &amp; macOS</span>
              </span>
              <h1 className="hero-title">Automatic USB &amp; cloud backup for action cameras</h1>
              <p className="hero-lede">
                Plug in an Insta360, DJI Action, or DCIM camera card and CamUP copies verified media to Google Drive, rclone clouds, and local NAS folders while keeping every original untouched.
              </p>
              <div className="hero-actions">
                <a className="btn-primary" href="https://github.com/eugmars825/CamUP/releases/tag/v0.3.0">
                  <DownloadIcon size={18} />
                  <span>Download CamUP v0.3.0</span>
                </a>
                <a className="btn-secondary" href="https://github.com/eugmars825/CamUP">View GitHub Repo</a>
              </div>
              <dl className="hero-specs tabular-nums">
                <div className="hero-spec-tile"><dt>PLATFORMS</dt><dd>Win x64 / macOS</dd></div>
                <div className="hero-spec-tile"><dt>DEDUPE</dt><dd>SQLite SHA-256</dd></div>
                <div className="hero-spec-tile"><dt>LICENSE</dt><dd>MITNC-1.0</dd></div>
              </dl>
            </div>
          </div>
        </section>

        <section id="previewer" className="band band-alt">
          <div className="f2-container">
            <div className="section-head">
              <h2 className="section-title">Folder Organization &amp; Deduplication Flow</h2>
              <p className="section-desc">
                Preview how CamUP normalizes sample filenames (illustrative layout examples) across supported camera types before uploading over rclone.
              </p>
            </div>

            <div className="previewer-card">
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
              <h2 className="section-title">Console Views (Live Acrylic Glass)</h2>
              <p className="section-desc">
                Actual screenshots from the CamUP v0.3.0 desktop window running live Windows 11 DWM Acrylic glass with borderless custom chrome.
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
                    initial={{ opacity: 0.92 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0.92 }}
                    transition={{ duration: 0.16 }}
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
              <h2 className="section-title">Download v0.3.0</h2>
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
