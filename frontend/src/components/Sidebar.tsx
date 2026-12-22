import { useEffect, useRef, useState, type ComponentType, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { ThemeMode, ViewId } from "../types";
import {
  BrandMark,
  IconClose,
  IconCloud,
  IconDock,
  IconLedger,
  IconMenu,
  IconMoon,
  IconRules,
  IconSidebarToggle,
  IconSun,
  IconTarget,
} from "./Icons";

interface SidebarProps {
  activeView: ViewId;
  onSelect: (view: ViewId) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  width: number;
  onResize: (nextWidth: number) => void;
  onResetWidth: () => void;
  mobileOpen: boolean;
  onOpenMobile: () => void;
  onCloseMobile: () => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  sseConnected: boolean;
  deviceCount: number;
  destinationCount: number;
}

const MIN_SIDEBAR_WIDTH = 180;
const MAX_SIDEBAR_WIDTH = 360;

const INGEST_NAV: Array<{ id: ViewId; label: string; icon: ComponentType<{ className?: string }> }> = [
  { id: "dock", label: "Live Dock", icon: IconDock },
  { id: "destinations", label: "Destinations", icon: IconTarget },
  { id: "cloud", label: "Insta360+ Cloud", icon: IconCloud },
];

const LEDGER_NAV: Array<{ id: ViewId; label: string; icon: ComponentType<{ className?: string }> }> = [
  { id: "history", label: "Backup History", icon: IconLedger },
  { id: "settings", label: "Rules & System", icon: IconRules },
];

export function Sidebar({
  activeView,
  onSelect,
  collapsed,
  onToggleCollapse,
  width,
  onResize,
  onResetWidth,
  mobileOpen,
  onOpenMobile,
  onCloseMobile,
  theme,
  onToggleTheme,
  sseConnected,
  deviceCount,
  destinationCount,
}: SidebarProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [isResizing, setIsResizing] = useState(false);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        onCloseMobile();
        triggerRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileOpen, onCloseMobile]);

  const handleNav = (id: ViewId) => {
    onSelect(id);
    onCloseMobile();
  };

  const handleResizeStart = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (collapsed || mobileOpen) return;
    ev.preventDefault();
    const startX = ev.clientX;
    const startWidth = width;
    setIsResizing(true);

    const onMove = (moveEv: PointerEvent) => {
      const next = Math.max(MIN_SIDEBAR_WIDTH, Math.min(MAX_SIDEBAR_WIDTH, Math.round(startWidth + (moveEv.clientX - startX))));
      onResize(next);
    };

    const onUp = () => {
      setIsResizing(false);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  };

  const handleResizeKeyDown = (ev: ReactKeyboardEvent<HTMLDivElement>) => {
    if (ev.key === "ArrowRight") {
      ev.preventDefault();
      onResize(Math.min(MAX_SIDEBAR_WIDTH, width + 16));
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      onResize(Math.max(MIN_SIDEBAR_WIDTH, width - 16));
    } else if (ev.key === "Home") {
      ev.preventDefault();
      onResetWidth();
    }
  };

  const sidebarStyle = !collapsed && !mobileOpen ? ({ "--sidebar-width": `${width}px` } as CSSProperties) : undefined;

  return (
    <>
      <header className="mobile-topbar">
        <div className="brand-lockup">
          <BrandMark />
          <span className="brand-name">CamUP</span>
        </div>
        <button
          ref={triggerRef}
          type="button"
          className="icon-btn"
          aria-label="Open navigation menu"
          aria-expanded={mobileOpen}
          onClick={onOpenMobile}
        >
          <IconMenu />
        </button>
      </header>

      <div
        className={`drawer-backdrop${mobileOpen ? " visible" : ""}`}
        aria-hidden="true"
        onClick={() => {
          onCloseMobile();
          triggerRef.current?.focus();
        }}
      />

      <aside
        className={`sidebar${collapsed ? " collapsed" : ""}${mobileOpen ? " mobile-open" : ""}${isResizing ? " resizing" : ""}`}
        style={sidebarStyle}
        aria-label="Primary navigation"
      >
        <div className="sidebar-header">
          <div className="brand-lockup">
            <BrandMark />
            <span className="brand-name">CamUP</span>
          </div>
          {mobileOpen ? (
            <button
              type="button"
              className="icon-btn"
              aria-label="Close navigation menu"
              onClick={() => {
                onCloseMobile();
                triggerRef.current?.focus();
              }}
            >
              <IconClose />
            </button>
          ) : (
            <button
              type="button"
              className="icon-btn"
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!collapsed}
              onClick={onToggleCollapse}
            >
              <IconSidebarToggle />
            </button>
          )}
        </div>

        <nav aria-label="Main sections">
          <div className="nav-group">
            <div className="nav-group-label">Ingest</div>
            <div className="nav-list">
              {INGEST_NAV.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                const badge =
                  item.id === "dock" && deviceCount > 0
                    ? String(deviceCount)
                    : item.id === "destinations" && destinationCount > 0
                      ? String(destinationCount)
                      : null;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`nav-item${active ? " active" : ""}`}
                    aria-current={active ? "page" : undefined}
                    aria-label={item.label}
                    onClick={() => handleNav(item.id)}
                  >
                    <Icon />
                    <span className="nav-label">{item.label}</span>
                    {badge ? <span className="nav-badge">{badge}</span> : null}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="nav-group">
            <div className="nav-group-label">Ledger</div>
            <div className="nav-list">
              {LEDGER_NAV.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`nav-item${active ? " active" : ""}`}
                    aria-current={active ? "page" : undefined}
                    aria-label={item.label}
                    onClick={() => handleNav(item.id)}
                  >
                    <Icon />
                    <span className="nav-label">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </nav>

        <div className="sidebar-footer">
          <button
            type="button"
            className="theme-toggle"
            aria-label={theme === "dark" ? "Switch to Daylight light theme" : "Switch to Darkroom dark theme"}
            onClick={onToggleTheme}
          >
            {theme === "dark" ? <IconSun /> : <IconMoon />}
            <span className="sidebar-footer-text">
              {theme === "dark" ? "Daylight Mode" : "Darkroom Mode"}
            </span>
          </button>
          <div className="connection-line">
            <span className={`state-dot${sseConnected ? " connected" : ""}`} aria-hidden="true" />
            <span className="sidebar-footer-text">
              {sseConnected ? "USB watcher live" : "Reconnecting"}
            </span>
          </div>
        </div>
        {!collapsed && !mobileOpen ? (
          <div
            className="sidebar-resizer"
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize sidebar"
            aria-valuemin={MIN_SIDEBAR_WIDTH}
            aria-valuemax={MAX_SIDEBAR_WIDTH}
            aria-valuenow={width}
            tabIndex={0}
            title="Drag to resize sidebar (double-click to reset)"
            onPointerDown={handleResizeStart}
            onDoubleClick={onResetWidth}
            onKeyDown={handleResizeKeyDown}
          />
        ) : null}
      </aside>
    </>
  );
}
