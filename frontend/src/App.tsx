import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { api } from "./api";
import {
  IconAlert,
  IconWinClose,
  IconWinMaximize,
  IconWinMinimize,
  IconWinRestore,
} from "./components/Icons";
import { Sidebar } from "./components/Sidebar";
import { ToastStack } from "./components/ToastStack";
import type {
  AppState,
  AutostartStatus,
  BackupJob,
  GlassMaterial,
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
const MATERIAL_STORAGE_KEY = "camup_material";
const SIDEBAR_WIDTH_KEY = "camup_sidebar_width";
const DEFAULT_SIDEBAR_WIDTH = 244;
const TERMINAL_JOB_STATUSES = new Set(["completed", "completed_with_errors", "failed", "canceled"]);

function mergeFreshJob(prevJob: BackupJob | undefined, incoming: BackupJob): BackupJob {
  if (!prevJob) return incoming;
  const prevDone = TERMINAL_JOB_STATUSES.has(prevJob.status);
  const nextDone = TERMINAL_JOB_STATUSES.has(incoming.status);
  if (prevDone && !nextDone) return prevJob;
  if (!prevDone && !nextDone) {
    const prevProcessed = prevJob.completed_files + prevJob.skipped_files + prevJob.failed_files;
    const nextProcessed = incoming.completed_files + incoming.skipped_files + incoming.failed_files;
    if (prevProcessed > nextProcessed) return prevJob;
  }
  return incoming;
}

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

function loadInitialMaterial(): GlassMaterial {
  try {
    const saved = window.localStorage.getItem(MATERIAL_STORAGE_KEY);
    if (
      saved === "mica" ||
      saved === "mica_alt" ||
      saved === "acrylic" ||
      saved === "solid"
    ) {
      return saved;
    }
  } catch {
    // Ignore storage access errors in restricted browsers.
  }
  return "mica";
}

export default function App() {
  const [activeView, setActiveView] = useState<ViewId>("dock");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState<number>(loadInitialSidebarWidth);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(loadInitialTheme);
  const [material, setMaterial] = useState<GlassMaterial>(loadInitialMaterial);
  const [customChrome, setCustomChrome] = useState(false);
  const [windowMaximized, setWindowMaximized] = useState(false);
  const mainScrollRef = useRef<HTMLDivElement>(null);
  const toastTimersRef = useRef<Map<string, number>>(new Map());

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
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.material = material;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
      window.localStorage.setItem(MATERIAL_STORAGE_KEY, material);
    } catch {
      // Ignore storage access errors.
    }

    let canceled = false;
    api
      .setWindowAppearance({ theme, material })
      .then((res) => {
        if (!canceled) {
          const val = res.native_backdrop ? "true" : "false";
          document.documentElement.dataset.nativeGlass = val;
          const chromeEnabled = Boolean(res.custom_chrome);
          setCustomChrome(chromeEnabled);
          setWindowMaximized(Boolean(res.maximized));
          document.documentElement.dataset.customChrome = chromeEnabled ? "true" : "false";
          try {
            window.localStorage.setItem("camup_native_glass", val);
          } catch {
            // Ignore storage access errors.
          }
        }
      })
      .catch(() => {
        if (!canceled) {
          document.documentElement.dataset.nativeGlass = "false";
          document.documentElement.dataset.customChrome = "false";
          setCustomChrome(false);
          setWindowMaximized(false);
          try {
            window.localStorage.setItem("camup_native_glass", "false");
          } catch {
            // Ignore storage access errors.
          }
        }
      });

    return () => {
      canceled = true;
    };
  }, [theme, material]);

  useEffect(() => {
    const timers = toastTimersRef.current;
    return () => {
      timers.forEach((timerId) => window.clearTimeout(timerId));
      timers.clear();
    };
  }, []);

  const dismissToast = useCallback((id: string) => {
    const existingTimer = toastTimersRef.current.get(id);
    if (existingTimer !== undefined) {
      window.clearTimeout(existingTimer);
      toastTimersRef.current.delete(id);
    }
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
      const timerId = window.setTimeout(() => dismissToast(id), undo ? 7000 : 4500);
      toastTimersRef.current.set(id, timerId);
    },
    [dismissToast]
  );

  const refreshState = useCallback(async () => {
    try {
      const data = await api.getState();
      setAppState((prev) => {
        if (!prev) return data;
        const prevById = new Map(prev.jobs.map((j) => [j.id, j]));
        const nextIds = new Set(data.jobs.map((j) => j.id));
        const mergedJobs = data.jobs.map((j) => mergeFreshJob(prevById.get(j.id), j));
        const keptLocal = prev.jobs.filter((j) => !nextIds.has(j.id));
        return { ...data, jobs: [...keptLocal, ...mergedJobs] };
      });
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
        const level =
          msg.data.stage === "login_error"
            ? "error"
            : msg.data.stage === "login_success"
              ? "success"
              : "info";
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

  const handleToggleTheme = useCallback(() => {
    setTheme((t) => (t === "dark" ? "light" : "dark"));
  }, []);

  const handleStartWindowDrag = useCallback(() => {
    void api.controlWindow("drag").catch(() => {});
  }, []);

  const handleToggleMaximize = useCallback(() => {
    void api
      .controlWindow("toggle_maximize")
      .then((res) => {
        if (res.ok) setWindowMaximized(Boolean(res.maximized));
      })
      .catch(() => {});
  }, []);

  const handleMinimizeWindow = useCallback(() => {
    void api.controlWindow("minimize").catch(() => {});
  }, []);

  const handleCloseWindow = useCallback(() => {
    void api.controlWindow("close").catch(() => {});
  }, []);

  const handleTopResize = useCallback(
    (edge: "resize_top" | "resize_top_left" | "resize_top_right") =>
      (ev: ReactPointerEvent<HTMLDivElement>) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        void api.controlWindow(edge).catch(() => {});
      },
    []
  );

  const handleTitlebarPointerDown = useCallback(
    (ev: ReactPointerEvent<HTMLDivElement>) => {
      if (ev.button !== 0 || ev.detail >= 2) return;
      handleStartWindowDrag();
    },
    [handleStartWindowDrag]
  );

  const handleSettingsUpdated = (settings: Settings) => {
    setAppState((prev) => (prev ? { ...prev, settings } : prev));
  };

  const handleAutostartUpdated = (autostart: AutostartStatus) => {
    setAppState((prev) => (prev ? { ...prev, autostart } : prev));
  };

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {customChrome && !windowMaximized ? (
        <>
          <div
            className="window-resize-edge window-resize-tl"
            aria-hidden="true"
            onPointerDown={handleTopResize("resize_top_left")}
          />
          <div
            className="window-resize-edge window-resize-top"
            aria-hidden="true"
            onPointerDown={handleTopResize("resize_top")}
          />
          <div
            className="window-resize-edge window-resize-tr"
            aria-hidden="true"
            onPointerDown={handleTopResize("resize_top_right")}
          />
        </>
      ) : null}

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
        onToggleTheme={handleToggleTheme}
        material={material}
        onChangeMaterial={setMaterial}
        sseConnected={sseConnected}
        deviceCount={appState?.devices.length || 0}
        destinationCount={appState?.destinations.length || 0}
        customChrome={customChrome}
        onStartWindowDrag={handleStartWindowDrag}
        onToggleMaximize={handleToggleMaximize}
      />

      <div className="main-scroll" ref={mainScrollRef}>
        {customChrome ? (
          <div className="window-titlebar">
            <div
              className="window-drag-surface"
              onPointerDown={handleTitlebarPointerDown}
              onDoubleClick={handleToggleMaximize}
            />
            <div className="window-controls">
              <button
                type="button"
                className="window-btn"
                aria-label="Minimize window"
                onClick={handleMinimizeWindow}
              >
                <IconWinMinimize />
              </button>
              <button
                type="button"
                className="window-btn"
                aria-label={windowMaximized ? "Restore window" : "Maximize window"}
                onClick={handleToggleMaximize}
              >
                {windowMaximized ? <IconWinRestore /> : <IconWinMaximize />}
              </button>
              <button
                type="button"
                className="window-btn window-btn-close"
                aria-label="Hide window to tray"
                onClick={handleCloseWindow}
              >
                <IconWinClose />
              </button>
            </div>
          </div>
        ) : null}
        <main id="main-content" tabIndex={-1} className="main-area">
          {loading ? (
            <div className="panel">
              <h1 className="page-title loading-title">Starting CamUP console</h1>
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
              onNavigateDestinations={() => setActiveView("destinations")}
              onNotify={(level, title, message) => pushToast(level, title, message)}
            />
          ) : activeView === "history" ? (
            <HistoryView
              destinations={appState.destinations}
              onNavigateDock={() => setActiveView("dock")}
              onNotify={(level, title, message) => pushToast(level, title, message)}
            />
          ) : (
            <RulesSettingsView
              settings={appState.settings}
              autostart={appState.autostart}
              theme={theme}
              onToggleTheme={handleToggleTheme}
              material={material}
              onChangeMaterial={setMaterial}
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
