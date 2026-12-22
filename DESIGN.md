# CamUP Design System

**Design Read:** Reading this as: Local media-ingest desktop console (CamUP) for action-camera creators backing up Insta360 and DJI Action USB footage to Google Drive and multi-cloud targets, in a Darkroom Ingest Console style (warm charcoal dark default with full daylight light mode toggle, single amber-orange interactive accent), dial `ENERGY 2 / RHYTHM 2 / MOTION 2`.

## Dials

- **ENERGY 2 (Balanced):** Purposeful hierarchy around connected cameras and active transfers, without loud promotional banners.
- **RHYTHM 2 (Consistent with breaks):** Shared navigation shell across five views, with distinct content compositions per job (dock bay + recent jobs, destination registry rows, cloud clip manifest, searchable ledger table, structured rules form).
- **MOTION 2 (Functional transitions):** 200ms blur-fade view/toast/banner entrances, 120ms tactile press detents (`scale(0.98)`), smooth progress bar width updates, zero endless pulsing loops, full `prefers-reduced-motion: reduce` support.

## Identity Motif

- **Viewfinder corner brackets:** Minimal 8px L-shaped corner ticks (`--border-strong`) frame the CamUP brand mark and the Live Camera Bay. This echoes action-camera LCD framing without decorative grids or stock illustrations.

## Semantic Color System (60-30-10)

Palette stays at two neutral surface/ink families plus one amber-orange clickable accent (`--action-primary`), with semantic status colors reserved strictly for backup state (always paired with icon and label).

### Darkroom Theme (Default)

60% dominant canvas (`--surface-base`), 30% elevated/recessed structure (`--surface-elevated`, `--surface-recessed`, `--border-subtle`), 10% amber accent reserved strictly for interactive controls and active focus rings.

```css
:root,
[data-theme="dark"] {
  --surface-base: #131210;
  --surface-elevated: #1c1a17;
  --surface-recessed: #0e0d0b;
  --surface-hover: #24211d;
  --surface-overlay: rgba(14, 13, 11, 0.72);

  --border-subtle: #2e2a25;
  --border-strong: #464038;

  --text-primary: #f3efe8;
  --text-secondary: #b4aba0;
  --text-muted: #938a7e;

  --action-primary: #e07a2e;
  --action-primary-hover: #ea8c44;
  --action-primary-active: #c96921;
  --action-primary-text: #131210;

  --status-success: #45b884;
  --status-success-bg: rgba(69, 184, 132, 0.14);
  --status-warning: #e5a93c;
  --status-warning-bg: rgba(229, 169, 60, 0.14);
  --status-error: #e5635d;
  --status-error-bg: rgba(229, 99, 93, 0.14);

  --focus-ring: #f0954f;
  --shadow-elevated: 0 12px 32px -8px rgba(8, 7, 5, 0.55);
}
```

### Daylight Theme (Toggle)

Intentional warm-paper palette, not a raw CSS invert.

```css
[data-theme="light"] {
  --surface-base: #f6f4ef;
  --surface-elevated: #ffffff;
  --surface-recessed: #ebe7de;
  --surface-hover: #efece5;
  --surface-overlay: rgba(24, 21, 17, 0.42);

  --border-subtle: #d9d3c7;
  --border-strong: #b8afa0;

  --text-primary: #181511;
  --text-secondary: #524b43;
  --text-muted: #665e55;

  --action-primary: #b54e0b;
  --action-primary-hover: #9c4208;
  --action-primary-active: #823606;
  --action-primary-text: #ffffff;

  --status-success: #18794e;
  --status-success-bg: rgba(24, 121, 78, 0.11);
  --status-warning: #9a5b00;
  --status-warning-bg: rgba(154, 91, 0, 0.12);
  --status-error: #c2302b;
  --status-error-bg: rgba(194, 48, 43, 0.11);

  --focus-ring: #b54e0b;
  --shadow-elevated: 0 10px 28px -8px rgba(24, 21, 17, 0.16);
}
```

### Neutral and Amber Scale Reference

- Warm Charcoal Neutral (`50` to `900`): `#F6F4EF`, `#EBE7DE`, `#D9D3C7`, `#B8AFA0`, `#938A7E`, `#665E55`, `#464038`, `#2E2A25`, `#1C1A17`, `#131210`
- Amber Action (`50` to `900`): `#FDF3EB`, `#F9DFC9`, `#F3BF94`, `#EA8C44`, `#E07A2E`, `#C96921`, `#B54E0B`, `#9C4208`, `#823606`, `#5A2504`

## Typography

- **UI and Headings:** `IBM Plex Sans` (weights 400, 500, 600, 700), bundled locally via `@fontsource/ibm-plex-sans`. Clean humanist-technical legibility for labels, headings, and long folder paths.
- **Telemetry and Paths:** `IBM Plex Mono` (weights 400, 500), bundled locally via `@fontsource/ibm-plex-mono`, used strictly for small tabular numeric counters, byte sizes, transfer rates, and relative file paths (`font-variant-numeric: tabular-nums`). Never used for large headings.

## Radius, Elevation, and Spacing

- **Radii:** Inputs/buttons `6px`, cards/panels `10px`, modals `12px`, status tags `4px` (no pill-everything uniformity).
- **Elevation:** Flat border separation for standard panels; shadow (`--shadow-elevated`) reserved strictly for modals and the floating Undo toast.
- **Glass:** Reserved only for the modal backdrop overlay (`backdrop-filter: blur(4px)`); solid surfaces everywhere else.
- **Icons:** Bespoke minimal 1.6px-stroke SVG glyphs in `frontend/src/components/Icons.tsx` tailored to camera dock, drives, cloud sync, folder organization, and history. Zero generic Lucide imports, zero emoji.

## Navigation Shell and View Hierarchy

- **Sidebar:** Two quiet groups (`Ingest`: Live Dock, Destinations, Insta360+ Cloud; `Ledger`: Backup History, Rules & System). Active destination uses a solid `--surface-hover` plate, bold text, and a 3px amber left edge notch that stays visible in collapsed icon-only rail mode and inside the mobile slide-over drawer. Collapse toggle exposes `aria-expanded`. Mobile breakpoint (`<= 900px`) uses a top header bar with a 44px menu trigger opening an Escape-closable drawer with focus restored on close.
- **Live Dock:** Primary focal point is the Live Camera Bay showing connected USB cameras (or MTP charge-mode warnings, or an actionable empty state with Scan Drives and Ingest Local Folder buttons). Secondary area shows active transfer progress bar and recent backup jobs (no generic 4-card stat row).
- **Destinations:** Action-oriented registry list of backup targets (Google Drive, OneDrive, Dropbox, S3/R2/B2, SFTP/WebDAV, Local/NAS). Deleting a destination executes immediately and surfaces a floating Undo toast.
- **Insta360+ Cloud:** Session auth card, region picker, clip manifest list, and rolling clip-by-clip transfer trigger wrapping `instapi360.exe` without ever deleting cloud originals.
- **Backup History:** Searchable, filterable ledger table ordered by deciding columns (File, Camera, Capture Date, Destination, Size, Status, Copy Path). Copy Path flashes confirmation and swaps label to `Copied`.
- **Rules & System:** Auto-backup toggle, folder organization template picker with live path preview, proxy/RAW filters, transfer concurrency, bandwidth cap, and Windows Startup tray toggle.

## Interactive States (All 5 Required)

Every button, tab, nav link, toggle, input, and select defines:
1. `default` with crisp `--border-subtle` / solid fill and `cursor: pointer` (enabled)
2. `hover` stepping one surface shade lighter/darker
3. `active` tactile detent `transform: scale(0.98)` over `120ms ease-out`
4. `focus-visible` high-contrast `2px solid var(--focus-ring)` with `2px` offset
5. `disabled` reduced opacity (`0.48`) with `cursor: not-allowed`

## Written Reasons (R-31)

- **Color:** Warm charcoal dark default suits video creators reviewing footage in dim workspaces while minimizing eye strain; warm-paper Daylight toggle supports bright field use; amber-orange signals active ingest controls distinctly from semantic green/red transfer states.
- **Layout:** Task-first split around the Live Camera Bay and transfer queue rather than a 4-stat-card dashboard template because creators plug in a camera to confirm detection, watch copy progress, and verify completion.
- **Typography:** IBM Plex Sans keeps dense camera labels readable and IBM Plex Mono tabular digits stop transfer sizes and speeds from jittering during live SSE updates.
- **Spacing:** Tighter 8px to 12px gaps inside data rows keep ledger records scannable; generous 24px to 32px spacing separates primary ingest controls from secondary settings.
- **Cards vs lists:** Elevated bay panels frame connected cameras because each device carries distinct actions and folder counts; destinations and history use clean horizontal ledger rows for rapid scanning.
- **Icons:** Custom minimal hardware-inspired SVGs match camera storage, cloud remotes, and file ledgers without importing a uniform generic icon pack or decorative emoji.
- **Motion:** 200ms blur-fade softens view/toast appearances and 120ms press detents give physical click feedback without endless looping distractions.
