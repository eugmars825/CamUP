import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { formatBytes, formatSpeed, formatTimestamp, statusLabel } from "../format";
import type {
  BackupJob,
  CloudClip,
  CloudPart,
  CloudStatus,
  Destination,
  LiveItemProgress,
} from "../types";
import {
  IconAlert,
  IconCheck,
  IconCloud,
  IconEye,
  IconGrid,
  IconImage,
  IconList,
  IconScan,
  IconVideo,
} from "../components/Icons";
import { MediaPreviewModal } from "../components/MediaPreviewModal";

interface Insta360CloudViewProps {
  destinations: Destination[];
  jobs: BackupJob[];
  liveItem: LiveItemProgress | null;
  onRefreshState: () => Promise<void>;
  onNotify: (level: "info" | "success" | "warning" | "error", title: string, message?: string) => void;
}

type MediaFilter = "all" | "video" | "image";
type ViewMode = "grid" | "table";

const CLOUD_TARGET_STORAGE_KEY = "camup_cloud_target_folders";

function loadSavedTargetFolders(): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(CLOUD_TARGET_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        return parsed as Record<string, string>;
      }
    }
  } catch {
    // Ignore storage access errors.
  }
  return {};
}

function saveTargetFolder(destId: string, folder: string): void {
  if (!destId) return;
  try {
    const cur = loadSavedTargetFolders();
    cur[destId] = folder;
    window.localStorage.setItem(CLOUD_TARGET_STORAGE_KEY, JSON.stringify(cur));
  } catch {
    // Ignore storage access errors.
  }
}

function defaultTargetFolder(dest: Destination | undefined): string {
  if (!dest) return "Insta360";
  const saved = loadSavedTargetFolders()[dest.id];
  if (typeof saved === "string" && saved.trim()) {
    return saved;
  }
  if (dest.provider === "drive") return "Insta360";
  return dest.target_path || "Insta360";
}

function jobTagClass(status: string): string {
  if (status === "completed") return "success";
  if (status === "failed") return "error";
  if (status === "completed_with_errors" || status === "canceled") return "warning";
  return "";
}

function itemMediaType(clip: CloudClip): "image" | "video" {
  if (clip.media_type === "image" || clip.media_type === "video") return clip.media_type;
  return clip.name.toUpperCase().startsWith("IMG_") || /\.(jpg|jpeg|insp|png|dng|raw)$/i.test(clip.name)
    ? "image"
    : "video";
}

export function Insta360CloudView({
  destinations,
  jobs,
  liveItem,
  onRefreshState,
  onNotify,
}: Insta360CloudViewProps) {
  const [status, setStatus] = useState<CloudStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);

  const [region, setRegion] = useState("auto");
  const [layout, setLayout] = useState<"Flat" | "ByMediaId">("Flat");
  const [destId, setDestId] = useState<string>("");
  const [targetFolder, setTargetFolder] = useState<string>("Insta360");

  const [clips, setClips] = useState<CloudClip[]>([]);
  const [activeRegion, setActiveRegion] = useState<string>("");
  const [clipErrors, setClipErrors] = useState<string[]>([]);
  const [loadingClips, setLoadingClips] = useState(false);
  const [transferring, setTransferring] = useState(false);
  const [clipFilter, setClipFilter] = useState("");
  const [mediaFilter, setMediaFilter] = useState<MediaFilter>("all");
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [showAllClips, setShowAllClips] = useState(false);

  const [previewItem, setPreviewItem] = useState<CloudClip | null>(null);
  const [previewParts, setPreviewParts] = useState<CloudPart[]>([]);
  const [previewTotalBytes, setPreviewTotalBytes] = useState<number | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewKind, setPreviewKind] = useState<"image" | "video" | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const previewReqIdRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewMediaIdRef = useRef<string | null>(null);

  const abortActivePreview = useCallback(() => {
    if (previewAbortRef.current) {
      previewAbortRef.current.abort();
      previewAbortRef.current = null;
    }
    const activeId = previewMediaIdRef.current;
    if (activeId) {
      previewMediaIdRef.current = null;
      api.cancelCloudPreview(activeId).catch(() => {});
    }
  }, []);

  useEffect(() => {
    return () => {
      abortActivePreview();
    };
  }, [abortActivePreview]);

  const selectedDest = destinations.find((d) => d.id === destId);
  const cloudJobs = jobs.filter((j) => j.camera_type === "Insta360_Cloud");
  const activeCloudJob = cloudJobs.find((j) => j.status === "running") || null;
  const lastCloudJob = !activeCloudJob ? cloudJobs[0] || null : null;

  const loadStatus = async () => {
    setLoadingStatus(true);
    setStatusError(null);
    try {
      const res = await api.getCloudStatus();
      setStatus(res);
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : "Could not check Insta360+ Cloud status.");
    } finally {
      setLoadingStatus(false);
    }
  };

  useEffect(() => {
    loadStatus();
  }, []);

  useEffect(() => {
    if (!destId && destinations.length > 0) {
      const enabled = destinations.find((d) => d.enabled) || destinations[0];
      setDestId(enabled.id);
      setTargetFolder(defaultTargetFolder(enabled));
    }
  }, [destinations, destId]);

  const handleDestChange = (nextId: string) => {
    setDestId(nextId);
    const nextDest = destinations.find((d) => d.id === nextId);
    setTargetFolder(defaultTargetFolder(nextDest));
  };

  const handleLogin = async () => {
    try {
      await api.startCloudLogin();
      onNotify("info", "Browser sign-in opened", "Sign in to Insta360+ Cloud, then refresh status.");
    } catch (err) {
      onNotify("error", "Login failed to start", err instanceof Error ? err.message : "Browser not found.");
    }
  };

  const handleLoadClips = async () => {
    setLoadingClips(true);
    setClipErrors([]);
    try {
      const res = await api.listCloudClips(region);
      setClips(res.clips);
      setActiveRegion(res.region);
      setClipErrors(res.errors);
      setShowAllClips(false);
    } catch (err) {
      setClipErrors([err instanceof Error ? err.message : "Could not list cloud media."]);
    } finally {
      setLoadingClips(false);
    }
  };

  const fetchPreviewForItem = async (item: CloudClip) => {
    abortActivePreview();
    const reqId = ++previewReqIdRef.current;
    const controller = new AbortController();
    previewAbortRef.current = controller;
    previewMediaIdRef.current = item.media_id;

    const queryRegion = activeRegion || region;
    setPreviewItem(item);
    setPreviewParts([]);
    setPreviewTotalBytes(null);
    setPreviewUrl(null);
    setPreviewKind(null);
    setPreviewError(null);
    setPreviewLoading(true);

    try {
      const partsRes = await api.getCloudParts(item.media_id, queryRegion, controller.signal);
      if (reqId !== previewReqIdRef.current) return;
      setPreviewParts(partsRes.parts);
      setPreviewTotalBytes(partsRes.total_bytes);
      if (partsRes.preview_url) {
        setPreviewUrl(partsRes.preview_url);
        setPreviewKind(partsRes.preview_kind);
        setPreviewLoading(false);
        previewMediaIdRef.current = null;
        return;
      }

      const prevRes = await api.generateCloudPreview(
        item.media_id,
        partsRes.region || queryRegion,
        controller.signal
      );
      if (reqId !== previewReqIdRef.current) return;
      setPreviewParts(prevRes.parts);
      setPreviewTotalBytes(prevRes.total_bytes);
      setPreviewUrl(prevRes.preview_url);
      setPreviewKind(prevRes.preview_kind);
      if (prevRes.thumbnail_url) {
        setClips((cur) =>
          cur.map((c) =>
            c.media_id === item.media_id
              ? { ...c, has_thumbnail: true, thumbnail_url: `${prevRes.thumbnail_url}?v=${Date.now()}` }
              : c
          )
        );
      }
      previewMediaIdRef.current = null;
    } catch (err) {
      if (reqId !== previewReqIdRef.current) return;
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setPreviewError(err instanceof Error ? err.message : "Could not load preview from Insta360+ Cloud.");
    } finally {
      if (reqId === previewReqIdRef.current) {
        setPreviewLoading(false);
        previewAbortRef.current = null;
        previewMediaIdRef.current = null;
      }
    }
  };

  const handleClosePreview = () => {
    previewReqIdRef.current += 1;
    abortActivePreview();
    setPreviewLoading(false);
    setPreviewItem(null);
  };

  const handleTransfer = async () => {
    setTransferring(true);
    try {
      const res = await api.startCloudTransfer({
        destination_id: destId || undefined,
        region,
        layout,
        target_folder: targetFolder.trim() || undefined,
        dry_run: false,
      });
      await onRefreshState();
      onNotify(
        "success",
        "Cloud backup started",
        `${res.clip_count} item(s) queued. Local staging clears after each item; cloud originals stay untouched.`
      );
    } catch (err) {
      onNotify("error", "Cloud transfer failed", err instanceof Error ? err.message : "Could not start transfer.");
    } finally {
      setTransferring(false);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    try {
      await api.cancelJob(jobId);
      onNotify("info", "Stopping cloud transfer", "Stopping safely after the current operation.");
    } catch (err) {
      onNotify("error", "Cancel failed", err instanceof Error ? err.message : "Could not cancel cloud job.");
    }
  };

  const effectiveTarget = targetFolder.trim() || selectedDest?.target_path || "";
  const previewPath = selectedDest
    ? selectedDest.provider === "local"
      ? `${effectiveTarget || selectedDest.target_path}${layout === "ByMediaId" ? "\\<mediaId>" : ""}`
      : `${selectedDest.remote_name}:${effectiveTarget}${layout === "ByMediaId" ? "/<mediaId>" : ""}`
    : effectiveTarget || "No destination selected";

  const videoCount = clips.filter((c) => itemMediaType(c) === "video").length;
  const imageCount = clips.filter((c) => itemMediaType(c) === "image").length;

  const filteredClips = clips.filter((c) => {
    const mtype = itemMediaType(c);
    if (mediaFilter !== "all" && mtype !== mediaFilter) return false;
    if (clipFilter.trim()) {
      const needle = clipFilter.trim().toLowerCase();
      return c.name.toLowerCase().includes(needle) || c.media_id.toLowerCase().includes(needle);
    }
    return true;
  });

  const visibleClips = showAllClips ? filteredClips : filteredClips.slice(0, 100);
  const totalApprox = clips.reduce((acc, c) => acc + c.approx_bytes, 0);

  const progressPct = activeCloudJob
    ? activeCloudJob.total_bytes > 0
      ? Math.min(100, Math.round((activeCloudJob.transferred_bytes / activeCloudJob.total_bytes) * 100))
      : activeCloudJob.total_files > 0
        ? Math.min(
            100,
            Math.round(((activeCloudJob.completed_files + activeCloudJob.skipped_files) / activeCloudJob.total_files) * 100)
          )
        : 0
    : 0;

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Insta360+ Cloud</h1>
          <p className="page-subtitle">
            Browse clips and images with on-demand previews, verify sizes and MD5 hashes through local staging, and move everything to your target folder without deleting cloud originals.
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn" onClick={loadStatus} disabled={loadingStatus}>
            <IconScan />
            <span>{loadingStatus ? "Checking..." : "Refresh Status"}</span>
          </button>
        </div>
      </div>

      {statusError ? (
        <div className="inline-banner error" role="alert">
          <IconAlert />
          <div>
            <strong>Status check failed:</strong> {statusError}
          </div>
        </div>
      ) : null}

      <section className="panel" aria-labelledby="cloud-session-heading">
        <div className="device-top">
          <div>
            <h2 id="cloud-session-heading" className="section-heading" style={{ marginBottom: 4 }}>
              Account Session
            </h2>
            {loadingStatus ? (
              <p className="device-meta">Checking instapi360 session status...</p>
            ) : status?.authenticated ? (
              <p className="device-meta mono">{status.account}</p>
            ) : (
              <p className="device-meta">{status?.message || "Not signed in."}</p>
            )}
            {status?.staging_dir ? (
              <p className="device-meta mono" style={{ marginTop: 6 }}>
                Staging: {status.staging_dir}
                {status.staging_free_bytes !== null && status.staging_free_bytes !== undefined
                  ? ` (${formatBytes(status.staging_free_bytes)} free)`
                  : ""}
              </p>
            ) : null}
          </div>
          {!loadingStatus && status ? (
            <span className={`status-tag ${status.authenticated ? "success" : "warning"}`}>
              {status.authenticated ? <IconCheck /> : <IconAlert />}
              {status.authenticated ? "Connected" : "Sign-in Required"}
            </span>
          ) : null}
        </div>

        {!loadingStatus && status && !status.authenticated ? (
          <div style={{ marginTop: 14 }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!status.binary_available || !status.browser_path}
              onClick={handleLogin}
            >
              Sign in with Browser
            </button>
          </div>
        ) : null}
      </section>

      {activeCloudJob ? (
        <section className="section-block panel" aria-labelledby="active-cloud-transfer-title">
          <div className="device-top" style={{ marginBottom: 12 }}>
            <div>
              <h2 id="active-cloud-transfer-title" className="section-heading" style={{ marginBottom: 2 }}>
                Active Cloud Transfer
              </h2>
              <div className="device-meta">
                {liveItem && liveItem.job_id === activeCloudJob.id
                  ? `${statusLabel(liveItem.status)}: ${liveItem.file_name} to ${liveItem.destination}`
                  : activeCloudJob.device_label}
              </div>
            </div>
            <button
              type="button"
              className="btn btn-sm btn-danger"
              onClick={() => handleCancelJob(activeCloudJob.id)}
            >
              Stop Transfer
            </button>
          </div>
          <div
            className="progress-track"
            role="progressbar"
            aria-valuenow={progressPct}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div className="progress-fill" style={{ width: `${progressPct}%` }} />
          </div>
          <div className="device-metrics tabular" style={{ marginTop: 12 }}>
            <div>
              <strong>{progressPct}%</strong>
              <span>Progress</span>
            </div>
            <div>
              <strong>
                {activeCloudJob.completed_files + activeCloudJob.skipped_files} / {activeCloudJob.total_files}
              </strong>
              <span>Items processed</span>
            </div>
            <div>
              <strong>{formatBytes(activeCloudJob.transferred_bytes)}</strong>
              <span>Verified bytes</span>
            </div>
            <div>
              <strong>{formatSpeed(activeCloudJob.speed_bps)}</strong>
              <span>Speed</span>
            </div>
            {activeCloudJob.failed_files > 0 ? (
              <div>
                <strong>{activeCloudJob.failed_files}</strong>
                <span>Failed</span>
              </div>
            ) : null}
          </div>
        </section>
      ) : lastCloudJob ? (
        <section className="section-block panel" aria-labelledby="last-cloud-job-title">
          <div className="device-top">
            <div>
              <h2 id="last-cloud-job-title" className="section-heading" style={{ marginBottom: 4 }}>
                Last Cloud Run
              </h2>
              <p className="device-meta tabular">
                {lastCloudJob.device_label} ({formatTimestamp(lastCloudJob.started_at)}) | {lastCloudJob.completed_files} moved, {lastCloudJob.skipped_files} skipped
                {lastCloudJob.failed_files > 0 ? `, ${lastCloudJob.failed_files} failed` : ""} ({formatBytes(lastCloudJob.transferred_bytes)})
              </p>
              {lastCloudJob.error_message ? (
                <p className="device-meta" style={{ color: "var(--status-error)", marginTop: 4 }}>
                  {lastCloudJob.error_message}
                </p>
              ) : null}
            </div>
            <span className={`status-tag ${jobTagClass(lastCloudJob.status)}`}>
              {lastCloudJob.status === "completed" ? <IconCheck /> : lastCloudJob.status === "failed" ? <IconAlert /> : null}
              {statusLabel(lastCloudJob.status)}
            </span>
          </div>
        </section>
      ) : null}

      <section className="section-block panel" aria-labelledby="cloud-clips-heading">
        <div style={{ marginBottom: 14 }}>
          <h2 id="cloud-clips-heading" className="section-heading" style={{ marginBottom: 4 }}>
            Cloud Clips &amp; Images
          </h2>
          <div className="device-meta mono">Destination path: {previewPath}</div>
        </div>

        <div className="filters-bar" style={{ marginBottom: 16 }}>
          <label htmlFor="cloud-region" className="sr-only">
            Cloud region
          </label>
          <select id="cloud-region" className="select" value={region} onChange={(ev) => setRegion(ev.target.value)}>
            <option value="auto">Auto-detect region</option>
            <option value="sg">Singapore (APAC)</option>
            <option value="global">Global (EU)</option>
            <option value="us">United States</option>
            <option value="jp">Japan</option>
            <option value="cn">Mainland China</option>
          </select>

          <label htmlFor="cloud-layout" className="sr-only">
            Folder layout
          </label>
          <select
            id="cloud-layout"
            className="select"
            value={layout}
            onChange={(ev) => setLayout(ev.target.value as "Flat" | "ByMediaId")}
          >
            <option value="Flat">Flat folder</option>
            <option value="ByMediaId">Subfolder per clip ID</option>
          </select>

          <label htmlFor="cloud-dest" className="sr-only">
            Target destination
          </label>
          <select
            id="cloud-dest"
            className="select"
            value={destId}
            onChange={(ev) => handleDestChange(ev.target.value)}
            disabled={destinations.length === 0}
          >
            {destinations.length === 0 ? (
              <option value="">No destinations</option>
            ) : (
              destinations.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))
            )}
          </select>

          <label htmlFor="cloud-target-folder" className="sr-only">
            Target folder
          </label>
          <input
            id="cloud-target-folder"
            className="input mono input-target-folder"
            type="text"
            placeholder="Insta360"
            value={targetFolder}
            onChange={(ev) => {
              const nextVal = ev.target.value;
              setTargetFolder(nextVal);
              if (destId) saveTargetFolder(destId, nextVal);
            }}
          />

          <button
            type="button"
            className="btn"
            onClick={handleLoadClips}
            disabled={loadingClips || !status?.authenticated}
          >
            {loadingClips ? "Listing..." : "List Clips & Images"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleTransfer}
            disabled={transferring || Boolean(activeCloudJob) || clips.length === 0 || !destId}
          >
            {transferring ? "Starting..." : activeCloudJob ? "Running..." : "Back Up All Media"}
          </button>
        </div>

        {clipErrors.length > 0 ? (
          <div className="inline-banner warning" role="alert">
            <IconAlert />
            <div>{clipErrors.join(" | ")}</div>
          </div>
        ) : null}

        {loadingClips ? (
          <p className="device-meta">Fetching clips and images from Insta360+ Cloud...</p>
        ) : clips.length === 0 ? (
          <div className="empty-state">
            <IconCloud />
            <h3>No cloud media loaded</h3>
            <p>
              Sign in above, then click List Clips &amp; Images to browse your videos and photos with on-demand previews before backing them up.
            </p>
          </div>
        ) : (
          <>
            <div className="media-toolbar">
              <div className="segmented-control" role="tablist" aria-label="Filter media type">
                <button
                  type="button"
                  role="tab"
                  aria-selected={mediaFilter === "all"}
                  className={`seg-btn${mediaFilter === "all" ? " active" : ""}`}
                  onClick={() => {
                    setMediaFilter("all");
                    setShowAllClips(false);
                  }}
                >
                  All <span className="tabular">({clips.length})</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mediaFilter === "video"}
                  className={`seg-btn${mediaFilter === "video" ? " active" : ""}`}
                  onClick={() => {
                    setMediaFilter("video");
                    setShowAllClips(false);
                  }}
                >
                  Clips <span className="tabular">({videoCount})</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mediaFilter === "image"}
                  className={`seg-btn${mediaFilter === "image" ? " active" : ""}`}
                  onClick={() => {
                    setMediaFilter("image");
                    setShowAllClips(false);
                  }}
                >
                  Images <span className="tabular">({imageCount})</span>
                </button>
              </div>

              <div className="media-toolbar-right">
                <label htmlFor="cloud-clip-filter" className="sr-only">
                  Filter by filename or ID
                </label>
                <input
                  id="cloud-clip-filter"
                  className="input input-clip-filter"
                  type="search"
                  placeholder="Filter by name or ID"
                  value={clipFilter}
                  onChange={(ev) => {
                    setClipFilter(ev.target.value);
                    setShowAllClips(false);
                  }}
                />

                <div className="segmented-control" role="group" aria-label="View layout">
                  <button
                    type="button"
                    aria-label="Grid view"
                    aria-pressed={viewMode === "grid"}
                    className={`seg-btn seg-icon${viewMode === "grid" ? " active" : ""}`}
                    onClick={() => setViewMode("grid")}
                  >
                    <IconGrid />
                  </button>
                  <button
                    type="button"
                    aria-label="Table view"
                    aria-pressed={viewMode === "table"}
                    className={`seg-btn seg-icon${viewMode === "table" ? " active" : ""}`}
                    onClick={() => setViewMode("table")}
                  >
                    <IconList />
                  </button>
                </div>
              </div>
            </div>

            <p className="device-meta tabular" style={{ margin: "0 0 12px" }}>
              Region: {activeRegion || region} | Showing {visibleClips.length} of {filteredClips.length} item(s)
              {totalApprox > 0 ? ` | Approx. ${formatBytes(totalApprox)}` : " | Exact sizes load on preview or transfer"}
            </p>

            {filteredClips.length === 0 ? (
              <div className="empty-state">
                <h3>No items match this filter</h3>
                <p>Switch back to All or clear the search box to see the rest of your cloud library.</p>
              </div>
            ) : viewMode === "grid" ? (
              <div className="media-grid">
                {visibleClips.map((clip) => {
                  const mtype = itemMediaType(clip);
                  return (
                    <article key={clip.media_id} className="media-card">
                      <button
                        type="button"
                        className="media-thumb-btn"
                        aria-label={`Preview ${clip.name}`}
                        onClick={() => fetchPreviewForItem(clip)}
                      >
                        <div className="media-thumb-frame">
                          {clip.thumbnail_url ? (
                            <img
                              src={clip.thumbnail_url}
                              alt={clip.name}
                              loading="lazy"
                              width={480}
                              height={270}
                              className="media-thumb-img"
                            />
                          ) : (
                            <div className="media-thumb-placeholder">
                              {mtype === "image" ? <IconImage /> : <IconVideo />}
                              <span>Click to preview</span>
                            </div>
                          )}
                          <span className="media-type-chip">
                            {mtype === "image" ? "Image" : "Clip"}
                          </span>
                        </div>
                      </button>
                      <div className="media-card-body">
                        <div className="media-card-title" title={clip.name}>
                          {clip.name}
                        </div>
                        <div className="media-card-meta tabular">
                          <span>{clip.capture_date || ""}</span>
                          <span>{clip.part_count} part(s)</span>
                        </div>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => fetchPreviewForItem(clip)}
                        >
                          <IconEye />
                          <span>Preview</span>
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="table-wrap">
                <table className="ledger-table">
                  <thead>
                    <tr>
                      <th>Preview</th>
                      <th>Type</th>
                      <th>Name</th>
                      <th>Media ID</th>
                      <th>Parts</th>
                      <th>Size</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleClips.map((clip) => {
                      const mtype = itemMediaType(clip);
                      return (
                        <tr key={clip.media_id}>
                          <td>
                            <div className="table-thumb">
                              {clip.thumbnail_url ? (
                                <img
                                  src={clip.thumbnail_url}
                                  alt={clip.name}
                                  loading="lazy"
                                  width={64}
                                  height={36}
                                  className="media-thumb-img"
                                />
                              ) : mtype === "image" ? (
                                <IconImage />
                              ) : (
                                <IconVideo />
                              )}
                            </div>
                          </td>
                          <td>
                            <span className="status-tag">{mtype === "image" ? "Image" : "Clip"}</span>
                          </td>
                          <td>{clip.name}</td>
                          <td className="mono">{clip.media_id}</td>
                          <td className="tabular">{clip.part_count}</td>
                          <td className="tabular">{clip.size_text}</td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => fetchPreviewForItem(clip)}
                            >
                              <IconEye />
                              <span>Preview</span>
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {filteredClips.length > visibleClips.length ? (
              <div style={{ marginTop: 14 }}>
                <button type="button" className="btn btn-sm" onClick={() => setShowAllClips(true)}>
                  Show all {filteredClips.length} items
                </button>
              </div>
            ) : null}
          </>
        )}
      </section>

      <MediaPreviewModal
        open={Boolean(previewItem)}
        title={previewItem?.name || "Media Preview"}
        mediaType={previewItem ? itemMediaType(previewItem) : "video"}
        subtitle={previewItem ? `Media ID: ${previewItem.media_id} | Region: ${activeRegion || region}` : undefined}
        previewUrl={previewUrl}
        previewKind={previewKind}
        loading={previewLoading}
        loadingLabel={
          previewItem && itemMediaType(previewItem) === "image"
            ? "Downloading image preview from Insta360+ Cloud..."
            : "Downloading clip preview from Insta360+ Cloud..."
        }
        error={previewError}
        parts={previewParts}
        totalBytes={previewTotalBytes}
        onRetry={previewItem ? () => fetchPreviewForItem(previewItem) : undefined}
        onClose={handleClosePreview}
      />
    </div>
  );
}
