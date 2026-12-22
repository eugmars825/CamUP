import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Sidebar } from "./components/Sidebar";
import { ToastStack } from "./components/ToastStack";
import { IconAlert } from "./components/Icons";
import type {
  AppState,
  AutostartStatus,
  LiveItemProgress,
  Settings,
  ThemeMode,
  ToastMessage,
  ViewId,
} from "./types";
import { DestinationsView } from "./views/DestinationsView";
import { HistoryView } from "./views/HistoryView";
import { Insta360CloudView } from "./views/Insta360CloudView";
import { LiveDockView } from "./views/LiveDockView";
import { RulesSettingsView } from "./views/RulesSettingsView";

const THEME_STORAGE_KEY = "camup_theme";
const SIDEBAR_WIDTH_KEY = "camup_sidebar_width";
const DEFAULT_SIDEBAR_WIDTH = 244;

function loadInitialSidebarWidth(): number {
  try {
    const raw = window.localStorage.getItem(SIDEBAR_WIDTH_KEY);
    if (raw) {
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        return Math.max(180, Math.min(360, Math.round(parsed)));
      }
    }
  } catch {
    // Ignore storage access errors in restricted browsers.
  }
  return DEFAULT_SIDEBAR_WIDTH;
}

function loadInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage access errors in restricted browsers.
  }
  return "dark";
}

export default function App() {
  const [activeView, setActiveView] = useState<ViewId>("dock");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState<number>(loadInitialSidebarWidth);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(loadInitialTheme);
  const mainScrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(sidebarWidth));
    } catch {
      // Ignore storage access errors.
    }
  }, [sidebarWidth]);

  useEffect(() => {
    if (mainScrollRef.current) {
      mainScrollRef.current.scrollTop = 0;
    }
  }, [activeView]);

  const [appState, setAppState] = useState<AppState | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [liveItem, setLiveItem] = useState<LiveItemProgress | null>(null);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage access errors.
    }
  }, [theme]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback(
    (
      level: ToastMessage["level"],
      title: string,
      message?: string,
      undo?: { label: string; action: () => void }
    ) => {
      const id = `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      const entry: ToastMessage = {
        id,
        level,
        title,
        message,
        undoLabel: undo?.label,
        onUndo: undo?.action,
      };
      setToasts((prev) => [...prev.slice(-3), entry]);
      window.setTimeout(() => dismissToast(id), undo ? 7000 : 4500);
    },
    [dismissToast]
  );

  const refreshState = useCallback(async () => {
    try {
      const data = await api.getState();
      setAppState(data);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Could not reach CamUP local service.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshState();
  }, [refreshState]);

  useEffect(() => {
    const source = new EventSource("/api/events");
    source.addEventListener("ready", () => setSseConnected(true));
    source.addEventListener("device_update", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        setAppState((prev) => (prev ? { ...prev, devices: msg.data.devices } : prev));
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("destination_update", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        setAppState((prev) => (prev ? { ...prev, destinations: msg.data.destinations } : prev));
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("settings_update", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        setAppState((prev) => (prev ? { ...prev, settings: msg.data.settings } : prev));
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("job_update", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        const updated = msg.data.job;
        setAppState((prev) => {
          if (!prev) return prev;
          const exists = prev.jobs.some((j) => j.id === updated.id);
          const nextJobs = exists
            ? prev.jobs.map((j) => (j.id === updated.id ? updated : j))
            : [updated, ...prev.jobs];
          return { ...prev, jobs: nextJobs };
        });
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("item_progress", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        setLiveItem(msg.data as LiveItemProgress);
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("toast", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        pushToast(msg.data.level || "info", msg.data.title || "Notice", msg.data.message);
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("oauth_status", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        if (msg.data.status === "connected") {
          pushToast("success", `Connected ${msg.data.remote}:`, "Remote is ready for backups.");
        } else if (msg.data.status === "error") {
          pushToast("error", `OAuth failed for ${msg.data.remote}`, msg.data.message);
        }
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.addEventListener("cloud_update", (ev) => {
      try {
        const msg = JSON.parse((ev as MessageEvent).data);
        const level = msg.data.stage === "login_error" ? "error" : msg.data.stage === "login_success" ? "success" : "info";
        pushToast(level, "Insta360+ Cloud", msg.data.message);
      } catch {
        // Ignore malformed SSE frames.
      }
    });
    source.onerror = () => setSseConnected(false);
    return () => {
      source.close();
    };
  }, [pushToast]);

  const handleSettingsUpdated = (settings: Settings) => {
    setAppState((prev) => (prev ? { ...prev, settings } : prev));
  };

  const handleAutostartUpdated = (autostart: AutostartStatus) => {
    setAppState((prev) => (prev ? { ...prev, autostart } : prev));
  };

  return (
    <div className="app-shell">
      <Sidebar
        activeView={activeView}
        onSelect={setActiveView}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        width={sidebarWidth}
        onResize={setSidebarWidth}
        onResetWidth={() => setSidebarWidth(DEFAULT_SIDEBAR_WIDTH)}
        mobileOpen={mobileOpen}
        onOpenMobile={() => setMobileOpen(true)}
        onCloseMobile={() => setMobileOpen(false)}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
        sseConnected={sseConnected}
        deviceCount={appState?.devices.length || 0}
        destinationCount={appState?.destinations.length || 0}
      />

      <div className="main-scroll" ref={mainScrollRef}>
        <main className="main-area">
        {loading ? (
          <div className="panel">
            <h1 className="page-title" style={{ fontSize: 18 }}>
              Starting CamUP console
            </h1>
            <p className="page-subtitle">Connecting to the local USB watcher and backup ledger...</p>
          </div>
        ) : loadError || !appState ? (
          <div className="inline-banner error" role="alert">
            <IconAlert />
            <div>
              <strong>Could not connect to CamUP:</strong> {loadError || "Unknown error."}{" "}
              <button type="button" className="btn-link" onClick={refreshState}>
                Retry
              </button>
            </div>
          </div>
        ) : activeView === "dock" ? (
          <LiveDockView
            devices={appState.devices}
            destinations={appState.destinations}
            jobs={appState.jobs}
            settings={appState.settings}
            liveItem={liveItem}
            onRefreshState={refreshState}
            onNavigateDestinations={() => setActiveView("destinations")}
            onNotify={(level, title, message) => pushToast(level, title, message)}
          />
        ) : activeView === "destinations" ? (
          <DestinationsView
            destinations={appState.destinations}
            onRefresh={refreshState}
            onNotify={pushToast}
          />
        ) : activeView === "cloud" ? (
          <Insta360CloudView
            destinations={appState.destinations}
            jobs={appState.jobs}
            liveItem={liveItem}
            onRefreshState={refreshState}
            onNotify={(level, title, message) => pushToast(level, title, message)}
          />
        ) : activeView === "history" ? (
          <HistoryView
            destinations={appState.destinations}
            onNotify={(level, title, message) => pushToast(level, title, message)}
          />
        ) : (
          <RulesSettingsView
            settings={appState.settings}
            autostart={appState.autostart}
            onUpdated={handleSettingsUpdated}
            onAutostartUpdated={handleAutostartUpdated}
            onNotify={(level, title, message) => pushToast(level, title, message)}
          />
        )}
        </main>
      </div>

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
