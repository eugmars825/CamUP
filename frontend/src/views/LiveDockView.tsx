import { useState, type FormEvent } from "react";
import { api } from "../api";
import { CAMERA_PROFILE_OPTIONS, cameraDisplayName, formatBytes, formatDriveLabel, formatSpeed, formatTimestamp, statusLabel } from "../format";
import type {
  BackupJob,
  ConnectedDevice,
  Destination,
  DeviceMediaItem,
  LiveItemProgress,
  Settings,
} from "../types";
import {
  IconAlert,
  IconCheck,
  IconEye,
  IconFolder,
  IconGrid,
  IconImage,
  IconList,
  IconScan,
  IconUsb,
  IconVideo,
} from "../components/Icons";
import { MediaPreviewModal } from "../components/MediaPreviewModal";
import { Modal } from "../components/Modal";
import { TransferProgressCard } from "../components/TransferProgressCard";

interface LiveDockViewProps {
  devices: ConnectedDevice[];
  destinations: Destination[];
  jobs: BackupJob[];
  settings: Settings;
  liveItem: LiveItemProgress | null;
  onRefreshState: () => Promise<void>;
  onNavigateDestinations: () => void;
  onNotify: (level: "info" | "success" | "warning" | "error", title: string, message?: string) => void;
}

function statusTagClass(status: string): string {
  if (status === "completed" || status === "verified") return "success";
  if (status === "failed" || status === "error") return "error";
  if (status === "paused_disconnected" || status === "completed_with_errors" || status === "canceled") return "warning";
  return "";
}

export function LiveDockView({
  devices,
  destinations,
  jobs,
  settings,
  liveItem,
  onRefreshState,
  onNavigateDestinations,
  onNotify,
}: LiveDockViewProps) {
  const [scanning, setScanning] = useState(false);
  const [busyDrive, setBusyDrive] = useState<string | null>(null);
  const [ingestOpen, setIngestOpen] = useState(false);
  const [folderPath, setFolderPath] = useState("");
  const [folderLabel, setFolderLabel] = useState("");
  const [cameraOverride, setCameraOverride] = useState("");
  const [ingestError, setIngestError] = useState<string | null>(null);
  const [ingestBusy, setIngestBusy] = useState(false);

  const [browseDevice, setBrowseDevice] = useState<ConnectedDevice | null>(null);
  const [deviceMedia, setDeviceMedia] = useState<DeviceMediaItem[]>([]);
  const [deviceMediaLoading, setDeviceMediaLoading] = useState(false);
  const [deviceMediaError, setDeviceMediaError] = useState<string | null>(null);
  const [deviceMediaFilter, setDeviceMediaFilter] = useState<"all" | "video" | "image">("all");
  const [deviceMediaSearch, setDeviceMediaSearch] = useState("");
  const [deviceMediaViewMode, setDeviceMediaViewMode] = useState<"grid" | "table">("grid");
  const [brokenThumbs, setBrokenThumbs] = useState<Record<string, boolean>>({});
  const [showAllUsbMedia, setShowAllUsbMedia] = useState(false);
  const [activeUsbPreview, setActiveUsbPreview] = useState<DeviceMediaItem | null>(null);

  const enabledDestCount = destinations.filter((d) => d.enabled).length;
  const activeJobs = jobs.filter((j) => j.status === "running");

  const handleRescan = async () => {
    setScanning(true);
    try {
      const res = await api.rescanDevices();
      await onRefreshState();
      onNotify("info", "Drive scan complete", `${res.devices.length} camera volume(s) detected.`);
    } catch (err) {
      onNotify("error", "Drive scan failed", err instanceof Error ? err.message : "Could not scan USB drives.");
    } finally {
      setScanning(false);
    }
  };

  const handleBackupNow = async (driveId: string) => {
    setBusyDrive(driveId);
    try {
      await api.backupDevice(driveId);
      await onRefreshState();
      onNotify("success", `Backup started for ${formatDriveLabel(driveId)}`, "Originals remain untouched on the camera card.");
    } catch (err) {
      onNotify("error", "Could not start backup", err instanceof Error ? err.message : "Backup failed to start.");
    } finally {
      setBusyDrive(null);
    }
  };

  const handleToggleIgnore = async (driveId: string) => {
    try {
      await api.ignoreDevice(driveId);
      await onRefreshState();
    } catch (err) {
      onNotify("error", "Could not update ignore list", err instanceof Error ? err.message : "Request failed.");
    }
  };

  const handleOpenBrowse = async (dev: ConnectedDevice) => {
    setBrowseDevice(dev);
    setDeviceMedia([]);
    setDeviceMediaError(null);
    setDeviceMediaFilter("all");
    setDeviceMediaSearch("");
    setDeviceMediaViewMode("grid");
    setBrokenThumbs({});
    setShowAllUsbMedia(false);
    setDeviceMediaLoading(true);
    try {
      const res = await api.getDeviceMedia(dev.drive_id);
      setDeviceMedia(res.items);
    } catch (err) {
      setDeviceMediaError(err instanceof Error ? err.message : "Could not read camera media.");
    } finally {
      setDeviceMediaLoading(false);
    }
  };

  const handleIngestSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setIngestError(null);
    if (!folderPath.trim()) {
      setIngestError("Enter a local folder path containing camera media.");
      return;
    }
    setIngestBusy(true);
    try {
      const res = await api.ingestFolder({
        folder_path: folderPath.trim(),
        label: folderLabel.trim() || undefined,
        camera_type: cameraOverride || undefined,
        start_backup: true,
      });
      setIngestOpen(false);
      setFolderPath("");
      setFolderLabel("");
      setCameraOverride("");
      await onRefreshState();
      onNotify("success", "Folder backup started", `${res.scanned_files ?? 0} media file(s) queued.`);
    } catch (err) {
      setIngestError(err instanceof Error ? err.message : "Could not ingest folder.");
    } finally {
      setIngestBusy(false);
    }
  };

  const handleCancelJob = async (jobId: string) => {
    try {
      await api.cancelJob(jobId);
      onNotify("info", "Stopping transfer", "Finishing current safe write before pausing.");
    } catch (err) {
      onNotify("error", "Cancel failed", err instanceof Error ? err.message : "Could not cancel job.");
    }
  };

  const handleRetryJob = async (jobId: string) => {
    try {
      await api.retryJob(jobId);
      await onRefreshState();
      onNotify("info", "Resuming backup", "Already verified files will be skipped automatically.");
    } catch (err) {
      onNotify("error", "Retry failed", err instanceof Error ? err.message : "Source unavailable.");
    }
  };

  const usbVideoCount = deviceMedia.filter((m) => m.media_type === "video").length;
  const usbImageCount = deviceMedia.filter((m) => m.media_type === "image").length;
  const filteredDeviceMedia = deviceMedia.filter((m) => {
    if (deviceMediaFilter !== "all" && m.media_type !== deviceMediaFilter) return false;
    if (deviceMediaSearch.trim()) {
      const needle = deviceMediaSearch.trim().toLowerCase();
      return (
        m.file_name.toLowerCase().includes(needle) ||
        m.relative_path.toLowerCase().includes(needle)
      );
    }
    return true;
  });
  const visibleDeviceMedia = showAllUsbMedia ? filteredDeviceMedia : filteredDeviceMedia.slice(0, 100);

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Live Dock</h1>
          <p className="page-subtitle">
            {settings.auto_backup_enabled
              ? "Auto-backup is active. Plug in an Insta360, GoPro, DJI, Sony, Canon, Nikon, Fujifilm, or DCIM/M4ROOT camera card to copy media safely."
              : "Auto-backup is paused. Connect a camera and trigger backups manually when ready."}
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn" onClick={handleRescan} disabled={scanning}>
            <IconScan />
            <span>{scanning ? "Scanning..." : "Scan Drives"}</span>
          </button>
          <button type="button" className="btn btn-primary" onClick={() => setIngestOpen(true)}>
            <IconFolder />
            <span>Ingest Local Folder</span>
          </button>
        </div>
      </div>

      {enabledDestCount === 0 ? (
        <div className="inline-banner warning" role="alert">
          <IconAlert />
          <div>
            <strong>No active backup destination.</strong> Add or enable Google Drive, another cloud remote, or a local backup folder before plugging in a camera.{" "}
            <button type="button" className="btn-link" onClick={onNavigateDestinations}>
              Open Destinations
            </button>
          </div>
        </div>
      ) : null}

      <section className="bay-frame" aria-labelledby="camera-bay-title">
        <div className="bay-corners" aria-hidden="true" />
        <h2 id="camera-bay-title" className="section-heading">
          Connected Cameras
        </h2>

        {devices.length === 0 ? (
          <div className="empty-state">
            <IconUsb />
            <h3>No camera mounted yet</h3>
            <p>
              Plug in your Insta360, GoPro, DJI, Sony, Canon, Nikon, or Fujifilm card reader (or switch a camera to File Transfer / U-Disk mode). You can also test backup rules right now using a local media folder.
            </p>
            <div className="header-actions">
              <button type="button" className="btn btn-primary" onClick={() => setIngestOpen(true)}>
                Choose Local Folder
              </button>
              <button type="button" className="btn" onClick={handleRescan} disabled={scanning}>
                {scanning ? "Scanning..." : "Rescan USB Ports"}
              </button>
            </div>
          </div>
        ) : (
          <div className="device-grid">
            {devices.map((dev) => (
              <article key={dev.drive_id} className="device-card">
                <div className="device-top">
                  <div>
                    <h3 className="device-name">{cameraDisplayName(dev.camera_type)}</h3>
                    <div className="device-meta mono">
                      {dev.mtp_only
                        ? dev.label
                        : dev.root_path.includes(":\\")
                          ? `${dev.drive_id}:\\ ${dev.label} (${dev.volume_serial})`
                          : `${dev.root_path} (${dev.volume_serial})`}
                    </div>
                  </div>
                  <span className={`status-tag ${dev.mtp_only ? "warning" : dev.ignored ? "" : "success"}`}>
                    {dev.mtp_only ? "Needs USB Mode" : dev.ignored ? "Auto Ignored" : "Ready"}
                  </span>
                </div>

                {dev.mtp_only ? (
                  <p className="device-meta">{dev.guidance}</p>
                ) : (
                  <>
                    <div className="device-metrics tabular">
                      <div>
                        <strong>{dev.total_files}</strong>
                        <span>Media files</span>
                      </div>
                      <div>
                        <strong>{formatBytes(dev.total_bytes)}</strong>
                        <span>Total size</span>
                      </div>
                      <div>
                        <strong>{dev.paired_groups}</strong>
                        <span>Clip groups</span>
                      </div>
                      {dev.proxy_count > 0 ? (
                        <div>
                          <strong>{dev.proxy_count}</strong>
                          <span>Proxy files</span>
                        </div>
                      ) : null}
                    </div>

                    <div className="device-actions">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={busyDrive === dev.drive_id || enabledDestCount === 0 || dev.total_files === 0}
                        onClick={() => handleBackupNow(dev.drive_id)}
                      >
                        {busyDrive === dev.drive_id ? "Starting..." : "Back Up Now"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={dev.total_files === 0}
                        onClick={() => handleOpenBrowse(dev)}
                      >
                        <IconEye />
                        <span>Browse Media</span>
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => handleToggleIgnore(dev.drive_id)}
                      >
                        {dev.ignored ? "Enable Auto-Backup" : "Ignore Auto-Backup"}
                      </button>
                    </div>
                  </>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      {activeJobs.map((job) => {
        const pct =
          job.total_bytes > 0
            ? Math.min(100, Math.round((job.transferred_bytes / job.total_bytes) * 100))
            : 0;
        const matchedLive = liveItem && liveItem.job_id === job.id ? liveItem : null;
        const metrics = [
          { label: "Progress", value: `${pct}%` },
          {
            label: "Transferred",
            value: `${formatBytes(job.transferred_bytes)} / ${formatBytes(job.total_bytes)}`,
          },
          { label: "Speed", value: formatSpeed(job.speed_bps) },
          {
            label: "Files processed",
            value: `${job.completed_files + job.skipped_files} / ${job.total_files}`,
          },
        ];
        if (job.failed_files > 0) {
          metrics.push({ label: "Failed", value: String(job.failed_files) });
        }
        return (
          <TransferProgressCard
            key={job.id}
            id={`active-transfer-${job.id}`}
            title={`Active Transfer: ${cameraDisplayName(job.camera_type)}`}
            subtitle={matchedLive ? `${matchedLive.file_name} to ${matchedLive.destination}` : job.device_label}
            percent={pct}
            metrics={metrics}
            onCancel={() => handleCancelJob(job.id)}
            cancelLabel="Stop Transfer"
          />
        );
      })}

      <section className="section-block" aria-labelledby="recent-jobs-title">
        <h2 id="recent-jobs-title" className="section-heading">
          Recent Backup Runs
        </h2>
        {jobs.length === 0 ? (
          <div className="panel empty-state">
            <h3>No backup runs recorded yet</h3>
            <p>Once a camera finishes copying or you ingest a local folder, every run appears here with verified and skipped counts.</p>
          </div>
        ) : (
          <div className="row-list">
            {jobs.slice(0, 8).map((job) => (
              <div key={job.id} className="registry-row">
                <div className="registry-main">
                  <div className="registry-title">
                    <span>{cameraDisplayName(job.camera_type)}</span>
                    <span className={`status-tag ${statusTagClass(job.status)}`}>
                      {job.status === "completed" ? <IconCheck /> : job.status === "failed" || job.status === "paused_disconnected" ? <IconAlert /> : null}
                      {statusLabel(job.status)}
                    </span>
                  </div>
                  <div className="registry-sub">
                    {job.device_label} ({formatTimestamp(job.started_at)})
                    {job.error_message ? ` | ${job.error_message}` : ""}
                  </div>
                </div>
                <div className="registry-actions tabular">
                  <span className="device-meta">
                    {job.completed_files} copied, {job.skipped_files} skipped
                    {job.failed_files > 0 ? `, ${job.failed_files} failed` : ""} ({formatBytes(job.transferred_bytes)})
                  </span>
                  {job.status === "failed" || job.status === "paused_disconnected" || job.status === "completed_with_errors" ? (
                    <button type="button" className="btn btn-sm" onClick={() => handleRetryJob(job.id)}>
                      Retry
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <Modal open={ingestOpen} title="Ingest Local Folder" onClose={() => setIngestOpen(false)}>
        <form onSubmit={handleIngestSubmit}>
          {enabledDestCount === 0 ? (
            <div className="inline-banner warning" role="alert">
              <IconAlert />
              <div>
                <strong>No active backup destination.</strong> Configure a destination before starting this backup.{" "}
                <button
                  type="button"
                  className="btn-link"
                  onClick={() => {
                    setIngestOpen(false);
                    onNavigateDestinations();
                  }}
                >
                  Open Destinations
                </button>
              </div>
            </div>
          ) : null}
          {ingestError ? (
            <div className="inline-banner error" role="alert">
              <IconAlert />
              <span>{ingestError}</span>
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="ingest-folder-path">Folder path</label>
            <div className="input-row">
              <input
                id="ingest-folder-path"
                className="input mono input-grow"
                type="text"
                placeholder="D:\CameraDump\DCIM"
                value={folderPath}
                onChange={(ev) => setFolderPath(ev.target.value)}
                required
              />
              <button
                type="button"
                className="btn"
                onClick={() => {
                  api
                    .pickFolder()
                    .then((res) => {
                      if (res.path) setFolderPath(res.path);
                    })
                    .catch(() => onNotify("error", "Browse failed", "Could not open folder picker."));
                }}
              >
                Browse
              </button>
            </div>
            <span className="field-hint">Originals in this folder stay untouched.</span>
          </div>
          <div className="field">
            <label htmlFor="ingest-camera-type">Camera profile (optional)</label>
            <select
              id="ingest-camera-type"
              className="select"
              value={cameraOverride}
              onChange={(ev) => setCameraOverride(ev.target.value)}
            >
              <option value="">Auto-detect from filenames and folders</option>
              {CAMERA_PROFILE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="ingest-label">Run label (optional)</label>
            <input
              id="ingest-label"
              className="input"
              type="text"
              placeholder="Weekend ride card"
              value={folderLabel}
              onChange={(ev) => setFolderLabel(ev.target.value)}
            />
          </div>
          <div className="modal-footer">
            <button type="button" className="btn" onClick={() => setIngestOpen(false)}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={ingestBusy || enabledDestCount === 0}>
              {ingestBusy ? "Scanning..." : "Start Backup"}
            </button>
          </div>
        </form>
      </Modal>

      <Modal
        open={Boolean(browseDevice)}
        title={
          browseDevice
            ? `${cameraDisplayName(browseDevice.camera_type)} Media (${formatDriveLabel(browseDevice.drive_id, browseDevice.label)})`
            : "Camera Media"
        }
        onClose={() => setBrowseDevice(null)}
        wide
      >
        {deviceMediaError ? (
          <div className="inline-banner error" role="alert">
            <IconAlert />
            <span>{deviceMediaError}</span>
          </div>
        ) : deviceMediaLoading ? (
          <p className="device-meta">Scanning camera clips and images...</p>
        ) : deviceMedia.length === 0 ? (
          <div className="empty-state">
            <h3>No media found</h3>
            <p>No supported clips or photos were found on this camera volume.</p>
          </div>
        ) : (
          <>
            <div className="media-toolbar">
              <div className="segmented-control" role="tablist" aria-label="Filter camera media">
                <button
                  type="button"
                  role="tab"
                  aria-selected={deviceMediaFilter === "all"}
                  className={`seg-btn${deviceMediaFilter === "all" ? " active" : ""}`}
                  onClick={() => {
                    setDeviceMediaFilter("all");
                    setShowAllUsbMedia(false);
                  }}
                >
                  All <span className="tabular">({deviceMedia.length})</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={deviceMediaFilter === "video"}
                  className={`seg-btn${deviceMediaFilter === "video" ? " active" : ""}`}
                  onClick={() => {
                    setDeviceMediaFilter("video");
                    setShowAllUsbMedia(false);
                  }}
                >
                  Clips <span className="tabular">({usbVideoCount})</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={deviceMediaFilter === "image"}
                  className={`seg-btn${deviceMediaFilter === "image" ? " active" : ""}`}
                  onClick={() => {
                    setDeviceMediaFilter("image");
                    setShowAllUsbMedia(false);
                  }}
                >
                  Images <span className="tabular">({usbImageCount})</span>
                </button>
              </div>

              <div className="media-toolbar-right">
                <label htmlFor="usb-media-filter" className="sr-only">
                  Filter camera media by filename or path
                </label>
                <input
                  id="usb-media-filter"
                  className="input input-clip-filter"
                  type="search"
                  placeholder="Filter by name or path"
                  value={deviceMediaSearch}
                  onChange={(ev) => {
                    setDeviceMediaSearch(ev.target.value);
                    setShowAllUsbMedia(false);
                  }}
                />

                <div className="segmented-control" role="group" aria-label="View layout">
                  <button
                    type="button"
                    aria-label="Grid view"
                    aria-pressed={deviceMediaViewMode === "grid"}
                    className={`seg-btn seg-icon${deviceMediaViewMode === "grid" ? " active" : ""}`}
                    onClick={() => setDeviceMediaViewMode("grid")}
                  >
                    <IconGrid />
                  </button>
                  <button
                    type="button"
                    aria-label="Table view"
                    aria-pressed={deviceMediaViewMode === "table"}
                    className={`seg-btn seg-icon${deviceMediaViewMode === "table" ? " active" : ""}`}
                    onClick={() => setDeviceMediaViewMode("table")}
                  >
                    <IconList />
                  </button>
                </div>
              </div>
            </div>

            <p className="device-meta tabular summary-line">
              Showing {visibleDeviceMedia.length} of {filteredDeviceMedia.length} item(s)
            </p>

            {filteredDeviceMedia.length === 0 ? (
              <div className="empty-state">
                <h3>No items match this filter</h3>
                <p>Switch back to All or clear the search box to view all media on this camera.</p>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => {
                    setDeviceMediaFilter("all");
                    setDeviceMediaSearch("");
                    setShowAllUsbMedia(false);
                  }}
                >
                  Clear Filters
                </button>
              </div>
            ) : deviceMediaViewMode === "grid" ? (
              <div className="media-grid">
                {visibleDeviceMedia.map((item) => {
                  const isBroken = Boolean(brokenThumbs[item.relative_path]);
                  return (
                    <article key={item.relative_path} className="media-card">
                      <button
                        type="button"
                        className="media-thumb-btn"
                        aria-label={`Preview ${item.file_name}`}
                        onClick={() => setActiveUsbPreview(item)}
                      >
                        <div className="media-thumb-frame">
                          {isBroken ? (
                            <div className="media-thumb-placeholder">
                              {item.media_type === "image" ? <IconImage /> : <IconVideo />}
                              <span>Preview unavailable</span>
                            </div>
                          ) : (
                            <img
                              src={item.thumbnail_url}
                              alt={item.file_name}
                              loading="lazy"
                              width={480}
                              height={270}
                              className="media-thumb-img"
                              onError={() =>
                                setBrokenThumbs((prev) => ({
                                  ...prev,
                                  [item.relative_path]: true,
                                }))
                              }
                            />
                          )}
                          <span className="media-type-chip">
                            {item.media_type === "image" ? "Image" : "Clip"}
                          </span>
                        </div>
                      </button>
                      <div className="media-card-body">
                        <div className="media-card-title" title={item.file_name}>
                          {item.file_name}
                        </div>
                        <div className="media-card-meta tabular">
                          <span>{item.capture_date}</span>
                          <span>{formatBytes(item.file_size)}</span>
                        </div>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setActiveUsbPreview(item)}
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
                      <th>Date</th>
                      <th>Size</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleDeviceMedia.map((item) => {
                      const isBroken = Boolean(brokenThumbs[item.relative_path]);
                      return (
                        <tr key={item.relative_path}>
                          <td>
                            <div className="table-thumb">
                              {isBroken ? (
                                item.media_type === "image" ? <IconImage /> : <IconVideo />
                              ) : (
                                <img
                                  src={item.thumbnail_url}
                                  alt={item.file_name}
                                  loading="lazy"
                                  width={64}
                                  height={36}
                                  className="media-thumb-img"
                                  onError={() =>
                                    setBrokenThumbs((prev) => ({
                                      ...prev,
                                      [item.relative_path]: true,
                                    }))
                                  }
                                />
                              )}
                            </div>
                          </td>
                          <td>
                            <span className="status-tag">{item.media_type === "image" ? "Image" : "Clip"}</span>
                          </td>
                          <td>{item.file_name}</td>
                          <td className="mono">{item.capture_date}</td>
                          <td className="tabular">{formatBytes(item.file_size)}</td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => setActiveUsbPreview(item)}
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
            {filteredDeviceMedia.length > visibleDeviceMedia.length ? (
              <div className="actions-spaced">
                <button type="button" className="btn btn-sm" onClick={() => setShowAllUsbMedia(true)}>
                  Show all {filteredDeviceMedia.length} items
                </button>
              </div>
            ) : null}
          </>
        )}
      </Modal>

      <MediaPreviewModal
        open={Boolean(activeUsbPreview)}
        title={activeUsbPreview?.file_name || "Preview"}
        mediaType={activeUsbPreview?.media_type || "video"}
        subtitle={activeUsbPreview ? `${activeUsbPreview.relative_path} | ${formatBytes(activeUsbPreview.file_size)}` : undefined}
        previewUrl={activeUsbPreview?.preview_url || null}
        previewKind={activeUsbPreview?.media_type || null}
        loading={false}
        error={null}
        onClose={() => setActiveUsbPreview(null)}
      />
    </div>
  );
}
