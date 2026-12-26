interface IconProps {
  className?: string;
}

function baseProps(className?: string) {
  return {
    className: className || "icon",
    width: 18,
    height: 18,
    viewBox: "0 0 20 20",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.65,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
  };
}

export function BrandMark() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3.5 8.5V5A1.5 1.5 0 0 1 5 3.5H8.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M15.5 3.5H19A1.5 1.5 0 0 1 20.5 5V8.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M20.5 15.5V19a1.5 1.5 0 0 1-1.5 1.5H15.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <path d="M8.5 20.5H5A1.5 1.5 0 0 1 3.5 19V15.5" stroke="#f5f1ea" strokeWidth="2.1" strokeLinecap="square" />
      <circle cx="12" cy="12" r="4.3" fill="#f08833" />
    </svg>
  );
}

export function IconDock({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="2.5" y="5" width="15" height="10" rx="2" />
      <circle cx="10" cy="10" r="2.7" />
      <path d="M6.5 5l1.1-2h4.8l1.1 2" />
    </svg>
  );
}

export function IconTarget({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="2.5" y="3.5" width="15" height="5" rx="1.2" />
      <rect x="2.5" y="11.5" width="15" height="5" rx="1.2" />
      <path d="M6 6h.01M6 14h.01M10 6h4.5M10 14h4.5" />
    </svg>
  );
}

export function IconCloud({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M6.2 15h8.2a3.3 3.3 0 0 0 .3-6.58A4.6 4.6 0 0 0 5.9 7.1a3.9 3.9 0 0 0 .3 7.9Z" />
      <path d="M10 11.2V16.5M8 13.2l2-2 2 2" />
    </svg>
  );
}

export function IconLedger({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="3" y="3" width="14" height="14" rx="1.6" />
      <path d="M6.5 7.2h7M6.5 10h7M6.5 12.8h4.2" />
    </svg>
  );
}

export function IconRules({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M3 6h9M15 6h2M3 14h4M10 14h7" />
      <circle cx="13.5" cy="6" r="1.7" />
      <circle cx="8.5" cy="14" r="1.7" />
    </svg>
  );
}

export function IconScan({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M16.5 10A6.5 6.5 0 1 1 14.6 5.4" />
      <path d="M14.5 3.3v2.6h2.6" />
    </svg>
  );
}

export function IconFolder({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M2.5 5.5A1.5 1.5 0 0 1 4 4h4l1.6 2H16a1.5 1.5 0 0 1 1.5 1.5v7A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5v-9Z" />
    </svg>
  );
}

export function IconPlus({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M10 4v12M4 10h12" />
    </svg>
  );
}

export function IconSun({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <circle cx="10" cy="10" r="3.2" />
      <path d="M10 2.5v1.6M10 15.9v1.6M2.5 10h1.6M15.9 10h1.6M4.7 4.7l1.1 1.1M14.2 14.2l1.1 1.1M15.3 4.7l-1.1 1.1M5.8 14.2l-1.1 1.1" />
    </svg>
  );
}

export function IconMoon({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M14.8 12.6A5.6 5.6 0 0 1 7.4 5.2a5.8 5.8 0 1 0 7.4 7.4Z" />
    </svg>
  );
}

export function IconSidebarToggle({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="2.5" y="3.5" width="15" height="13" rx="1.6" />
      <path d="M7.5 3.5v13" />
    </svg>
  );
}

export function IconMenu({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M3 5.5h14M3 10h14M3 14.5h14" />
    </svg>
  );
}

export function IconClose({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M5 5l10 10M15 5L5 15" />
    </svg>
  );
}

export function IconCheck({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M4.2 10.2l3.8 3.8 7.8-8" />
    </svg>
  );
}

export function IconAlert({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M10 3.2l7.2 13H2.8L10 3.2Z" />
      <path d="M10 8v3.6M10 14h.01" />
    </svg>
  );
}

export function IconCopy({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="7" y="7" width="9.5" height="9.5" rx="1.4" />
      <path d="M13 7V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v6.5A1.5 1.5 0 0 0 5 13h2" />
    </svg>
  );
}

export function IconTrash({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M4 5.8h12M7.5 5.8V4h5v1.8M5.8 5.8l.7 10.4a1 1 0 0 0 1 .9h5a1 1 0 0 0 1-.9l.7-10.4" />
    </svg>
  );
}

export function IconDownload({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M10 3.5v9M6.8 9.4l3.2 3.2 3.2-3.2M3.5 15.8h13" />
    </svg>
  );
}

export function IconUsb({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M10 16.8V3.5M7.8 5.8L10 3.5l2.2 2.3M10 13l-3.5-2.5V8.3M10 11.2l3.5-2V7" />
      <circle cx="10" cy="16.8" r="1.1" fill="currentColor" />
      <circle cx="6.5" cy="7.5" r="1" fill="currentColor" />
      <rect x="12.5" y="5.5" width="2" height="2" fill="currentColor" />
    </svg>
  );
}

export function IconImage({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="2.8" y="4" width="14.4" height="12" rx="1.6" />
      <circle cx="7.2" cy="8.2" r="1.3" />
      <path d="M4.2 14.5l3.6-3.4 2.7 2.5 2.4-2.1 2.9 3" />
    </svg>
  );
}

export function IconVideo({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="2.5" y="5" width="11" height="10" rx="1.6" />
      <path d="M13.5 8.5l4-2.2v7.4l-4-2.2" />
    </svg>
  );
}

export function IconGrid({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <rect x="3" y="3" width="5.8" height="5.8" rx="1" />
      <rect x="11.2" y="3" width="5.8" height="5.8" rx="1" />
      <rect x="3" y="11.2" width="5.8" height="5.8" rx="1" />
      <rect x="11.2" y="11.2" width="5.8" height="5.8" rx="1" />
    </svg>
  );
}

export function IconList({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M3.5 5.5h13M3.5 10h13M3.5 14.5h13" />
    </svg>
  );
}

export function IconEye({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M2.5 10s2.8-5 7.5-5 7.5 5 7.5 5-2.8 5-7.5 5-7.5-5-7.5-5Z" />
      <circle cx="10" cy="10" r="2.2" />
    </svg>
  );
}

export function IconEdit({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M12.8 3.6l3.6 3.6L6.9 16.7H3.3v-3.6l9.5-9.5Z" />
      <path d="M11 5.4l3.6 3.6" />
    </svg>
  );
}

export function IconLayers({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M10 3.2 17 7l-7 3.8L3 7l7-3.8Z" />
      <path d="M3 10.2 10 14l7-3.8" />
      <path d="M3 13.4 10 17.2l7-3.8" />
    </svg>
  );
}

export function IconChevronDown({ className }: IconProps) {
  return (
    <svg {...baseProps(className)}>
      <path d="M5.5 7.5 10 12l4.5-4.5" />
    </svg>
  );
}

export function IconWinMinimize() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden="true">
      <path d="M3.5 8.5h9" />
    </svg>
  );
}

export function IconWinMaximize() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" aria-hidden="true">
      <rect x="3.5" y="3.5" width="9" height="9" rx="1.2" />
    </svg>
  );
}

export function IconWinRestore() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" aria-hidden="true">
      <rect x="3" y="5.2" width="7.5" height="7.5" rx="1" />
      <path d="M5.8 5.2V3.9a1 1 0 0 1 1-1h5.2a1 1 0 0 1 1 1v5.2a1 1 0 0 1-1 1h-1.3" />
    </svg>
  );
}

export function IconWinClose() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden="true">
      <path d="M4 4l8 8M12 4l-8 8" />
    </svg>
  );
}
