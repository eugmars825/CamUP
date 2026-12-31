import { useEffect, useRef, useState, type ComponentType, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { GlassMaterial, ThemeMode, ViewId } from "../types";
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
  IconTrafficClose,
  IconTrafficMaximize,
  IconTrafficMinimize,
  IconTrafficRestore,
} from "./Icons";
import { MaterialMenu } from "./MaterialMenu";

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
  material: GlassMaterial;
  onChangeMaterial: (next: GlassMaterial) => void;
  sseConnected: boolean;
  deviceCount: number;
  destinationCount: number;
  updateAvailable?: boolean;
  customChrome?: boolean;
  windowMaximized?: boolean;
  onStartWindowDrag?: () => void;
  onToggleMaximize?: () => void;
  onMinimizeWindow?: () => void;
  onCloseWindow?: () => void;
}

const MIN_SIDEBAR_WIDTH = 180;
const MAX_SIDEBAR_WIDTH = 360;
const DRAWER_FOCUSABLE_SELECTOR =
  'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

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
  material,
  onChangeMaterial,
  sseConnected,
  deviceCount,
  destinationCount,
  updateAvailable = false,
  customChrome = false,
  windowMaximized = false,
  onStartWindowDrag,
  onToggleMaximize,
  onMinimizeWindow,
  onCloseWindow,
}: SidebarProps) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);
  const [isResizing, setIsResizing] = useState(false);

  useEffect(() => {
    if (!mobileOpen) return;
    const focusTimer = window.requestAnimationFrame(() => {
      closeBtnRef.current?.focus();
    });
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        onCloseMobile();
        triggerRef.current?.focus();
        return;
      }
      if (ev.key === "Tab" && sidebarRef.current) {
        const focusables = Array.from(
          sidebarRef.current.querySelectorAll<HTMLElement>(DRAWER_FOCUSABLE_SELECTOR)
        ).filter((el) => el.offsetParent !== null || el === document.activeElement);
        if (focusables.length === 0) {
          ev.preventDefault();
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (ev.shiftKey) {
          if (!active || active === first || !sidebarRef.current.contains(active)) {
            ev.preventDefault();
            last.focus();
          }
        } else if (!active || active === last || !sidebarRef.current.contains(active)) {
          ev.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.cancelAnimationFrame(focusTimer);
      window.removeEventListener("keydown", onKey);
    };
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

  const handleHeaderPointerDown = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (!customChrome || ev.button !== 0 || ev.detail >= 2) return;
    const target = ev.target as HTMLElement | null;
    if (target?.closest("button, a, input, select")) return;
    onStartWindowDrag?.();
  };

  const handleHeaderDoubleClick = (ev: React.MouseEvent<HTMLDivElement>) => {
    if (!customChrome) return;
    const target = ev.target as HTMLElement | null;
    if (target?.closest("button, a, input, select")) return;
    onToggleMaximize?.();
  };

  const sidebarStyle = !collapsed && !mobileOpen ? ({ "--sidebar-width": `${width}px` } as CSSProperties) : undefined;

  const renderTrafficLights = () => (
    <div className="window-traffic-lights" role="group" aria-label="Window controls">
      <button
        type="button"
        className="traffic-dot traffic-close"
        aria-label="Hide window to tray"
        title="Hide to tray"
        onClick={onCloseWindow}
      >
        <IconTrafficClose />
      </button>
      <button
        type="button"
        className="traffic-dot traffic-minimize"
        aria-label="Minimize window"
        title="Minimize"
        onClick={onMinimizeWindow}
      >
        <IconTrafficMinimize />
      </button>
      <button
        type="button"
        className="traffic-dot traffic-maximize"
        aria-label={windowMaximized ? "Restore window" : "Maximize window"}
        title={windowMaximized ? "Restore" : "Maximize"}
        onClick={onToggleMaximize}
      >
        {windowMaximized ? <IconTrafficRestore /> : <IconTrafficMaximize />}
      </button>
    </div>
  );

  return (
    <>
      <header className="mobile-topbar">
        <div className="mobile-topbar-left">
          {customChrome ? renderTrafficLights() : null}
          <div className="brand-lockup">
            <span className="brand-badge">
              <BrandMark />
            </span>
            <span className="brand-copy">
              <span className="brand-name">CamUP</span>
              <span className="brand-tagline">Auto camera backup</span>
            </span>
          </div>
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
        ref={sidebarRef}
        className={`sidebar${collapsed ? " collapsed" : ""}${mobileOpen ? " mobile-open" : ""}${isResizing ? " resizing" : ""}`}
        style={sidebarStyle}
        aria-label="Primary navigation"
      >
        {customChrome ? (
          <div
            className="sidebar-traffic-bar"
            onPointerDown={handleHeaderPointerDown}
            onDoubleClick={handleHeaderDoubleClick}
          >
            {renderTrafficLights()}
          </div>
        ) : null}
        <div
          className={`sidebar-header${customChrome ? " draggable" : ""}`}
          onPointerDown={handleHeaderPointerDown}
          onDoubleClick={handleHeaderDoubleClick}
        >
          <div className="brand-lockup">
            <span className="brand-badge">
              <BrandMark />
            </span>
            <span className="brand-copy">
              <span className="brand-name">CamUP</span>
              <span className="brand-tagline">Auto camera backup</span>
            </span>
          </div>
          {mobileOpen ? (
            <button
              ref={closeBtnRef}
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
                const showUpdateBadge = item.id === "settings" && updateAvailable;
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
                    {showUpdateBadge ? (
                      <span className="nav-badge" title="Update available">
                        New
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </div>
        </nav>

        <div className="sidebar-footer">
          <MaterialMenu
            value={material}
            onChange={onChangeMaterial}
            placement={collapsed && !mobileOpen ? "right" : "up"}
            compact={collapsed && !mobileOpen}
            id="sidebar-material-menu"
          />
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
