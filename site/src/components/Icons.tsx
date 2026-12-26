interface IconProps { size?: number; }

export function SunIcon({ size = 18 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function MoonIcon({ size = 18 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12.8A8.5 8.5 0 1 1 11.2 3a6.7 6.7 0 0 0 9.8 9.8Z" />
    </svg>
  );
}

export function PlayIcon({ size = 16 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l10-6.5L8 5.5Z" /></svg>;
}

export function PauseIcon({ size = 16 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6.5" y="5" width="4" height="14" rx="1" /><rect x="13.5" y="5" width="4" height="14" rx="1" /></svg>;
}

export function CameraDockIcon({ size = 20 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3.5 8.5V5A1.5 1.5 0 0 1 5 3.5H8.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M15.5 3.5H19A1.5 1.5 0 0 1 20.5 5V8.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M20.5 15.5V19a1.5 1.5 0 0 1-1.5 1.5H15.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M8.5 20.5H5A1.5 1.5 0 0 1 3.5 19V15.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <circle cx="12" cy="12" r="4.3" fill="#f08833" />
    </svg>
  );
}

export function DownloadIcon({ size = 16 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 4v11m0 0-4-4m4 4 4-4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
    </svg>
  );
}

export function CopyIcon({ size = 16 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" />
    </svg>
  );
}

export function CheckIcon({ size = 16 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>;
}

export function MenuIcon({ size = 20 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16" /></svg>;
}

export function CloseIcon({ size = 20 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>;
}

export function ExpandIcon({ size = 16 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 4h5v5M9 20H4v-5M20 4l-6 6M4 20l6-6" /></svg>;
}

export function LayersIcon({ size = 17 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3.5 21 8l-9 4.5L3 8l9-4.5Z" />
      <path d="M3 12.2 12 16.7l9-4.5" />
      <path d="M3 16.2 12 20.7l9-4.5" />
    </svg>
  );
}

export function ChevronDownIcon({ size = 15 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m6 9 6 6 6-6" />
    </svg>
  );
}

export function ArrowRightIcon({ size = 16 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14m-6-6 6 6-6 6" />
    </svg>
  );
}

export function GitHubIcon({ size = 18 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0 1 12 6.844a9.59 9.59 0 0 1 2.504.337c1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0 0 22 12.017C22 6.484 17.522 2 12 2Z" />
    </svg>
  );
}

export function PlusIcon({ size = 18 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}

export function SunBurstIcon({ size = 14 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="4.5" fill="currentColor" />
      <path d="M12 1.8v3.6M12 18.6v3.6M1.8 12h3.6M18.6 12h3.6M4.79 4.79l2.55 2.55M16.66 16.66l2.55 2.55M19.21 4.79l-2.55 2.55M7.34 16.66l-2.55 2.55" stroke="currentColor" strokeWidth="2.1" strokeLinecap="square" />
    </svg>
  );
}

export function ArrowUpIcon({ size = 16 }: IconProps) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.85" strokeLinecap="square" strokeLinejoin="miter" aria-hidden="true">
      <path d="M12 19V5m0 0-6 6m6-6 6 6" />
    </svg>
  );
}

export function CamUPWordmark({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 1404 216"
      preserveAspectRatio="xMidYMid meet"
      role="img"
      aria-label="CamUP"
    >
      <text
        x="0"
        y="196"
        fill="currentColor"
        fontFamily="IBM Plex Sans, system-ui, sans-serif"
        fontWeight="700"
        fontSize="244"
        letterSpacing="-14"
        textLength="1328"
        lengthAdjust="spacingAndGlyphs"
      >
        CAMUP
      </text>
      <circle cx="1368" cy="48" r="24" fill="none" stroke="currentColor" strokeWidth="6" />
      <text
        x="1368"
        y="59"
        fill="currentColor"
        textAnchor="middle"
        fontFamily="IBM Plex Sans, system-ui, sans-serif"
        fontWeight="700"
        fontSize="28"
      >
        R
      </text>
    </svg>
  );
}

export function MarqueeGlyph({ variant }: { variant: "sun" | "aperture" | "asterisk" | "rings" }) {
  if (variant === "sun") {
    return (
      <svg className="marquee-glyph" viewBox="0 0 56 56" fill="none" aria-hidden="true">
        <circle cx="28" cy="28" r="10" fill="currentColor" />
        <path d="M28 4v9M28 43v9M4 28h9M43 28h9M11.03 11.03l6.36 6.36M38.61 38.61l6.36 6.36M44.97 11.03l-6.36 6.36M17.39 38.61l-6.36 6.36" stroke="currentColor" strokeWidth="4.2" strokeLinecap="square" />
      </svg>
    );
  }
  if (variant === "aperture") {
    return (
      <svg className="marquee-glyph" viewBox="0 0 56 56" fill="none" aria-hidden="true">
        <circle cx="28" cy="28" r="21" stroke="currentColor" strokeWidth="4" />
        <circle cx="28" cy="28" r="7.5" fill="var(--sun-accent)" />
        <path d="M28 7v11M49 28H38M28 49V38M7 28h11" stroke="currentColor" strokeWidth="3.2" />
      </svg>
    );
  }
  if (variant === "asterisk") {
    return (
      <svg className="marquee-glyph" viewBox="0 0 56 56" fill="none" aria-hidden="true">
        <path d="M28 6v44M6 28h44M12.4 12.4l31.2 31.2M43.6 12.4 12.4 43.6M19.6 7.8l16.8 40.4M48.2 19.6 7.8 36.4" stroke="currentColor" strokeWidth="3.6" strokeLinecap="square" />
      </svg>
    );
  }
  return (
    <svg className="marquee-glyph" viewBox="0 0 56 56" fill="none" aria-hidden="true">
      <circle cx="28" cy="28" r="22" stroke="currentColor" strokeWidth="3.4" />
      <circle cx="28" cy="28" r="13" stroke="currentColor" strokeWidth="3.4" />
      <circle cx="28" cy="28" r="5" fill="currentColor" />
    </svg>
  );
}

export function HeroSunAperture({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 420 420" fill="none" aria-hidden="true">
      <circle cx="210" cy="210" r="196" fill="var(--sun-accent)" fillOpacity="0.16" />
      <g stroke="var(--sun-accent)" strokeWidth="4" strokeLinecap="square">
        <path d="M210 10v34M210 376v34M10 210h34M376 210h34" />
        <path d="M68.6 68.6l24 24M327.4 327.4l24 24M351.4 68.6l-24 24M92.6 327.4l-24 24" />
        <path d="M133.5 25.3l13 31.4M273.5 363.3l13 31.4M25.3 286.5l31.4-13M363.3 146.5l31.4-13" />
        <path d="M286.5 25.3l-13 31.4M146.5 363.3l-13 31.4M394.7 286.5l-31.4-13M56.7 146.5l-31.4-13" />
      </g>
      <circle cx="210" cy="210" r="134" fill="var(--sun-accent)" />
      <circle cx="210" cy="210" r="112" stroke="#14100B" strokeWidth="2.5" strokeDasharray="8 6" />
      <path d="M168 168l84 0M252 168l0 84M252 252l-84 0M168 252l0-84" stroke="#14100B" strokeWidth="1.5" strokeOpacity="0.18" />
      <path d="M210 116v58M291.4 163l-50.2 29M291.4 257l-50.2-29M210 304v-58M128.6 257l50.2-29M128.6 163l50.2 29" stroke="#14100B" strokeWidth="3.2" />
      <circle cx="210" cy="210" r="46" fill="#14100B" />
      <circle cx="210" cy="210" r="18" fill="var(--sun-accent-bright)" />
      <circle cx="220" cy="200" r="6" fill="#FFF9EE" fillOpacity="0.88" />
    </svg>
  );
}
