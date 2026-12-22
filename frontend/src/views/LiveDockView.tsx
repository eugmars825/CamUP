import { useState, type FormEvent } from "react";
import { api } from "../api";
import { cameraDisplayName, formatBytes, formatSpeed, formatTimestamp, statusLabel } from "../format";
import type {
  BackupJob,
  ConnectedDevice,
  Destination,
  DeviceMediaItem,
  LiveItemProgress,
  Settings,
} from "../types";
import { IconAlert, IconCheck, IconEye, IconFolder, IconImage, IconScan, IconUsb, IconVideo } from "../components/Icons";
import { MediaPreviewModal } from "../components/MediaPreviewModal";
import { Modal } from "../components/Modal";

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
      onNotify("success", `Backup started for ${driveId}:`, "Originals remain untouched on the camera card.");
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

  const filteredDeviceMedia = deviceMedia.filter(
    (m) => deviceMediaFilter === "all" || m.media_type === deviceMediaFilter
  );
  const visibleDeviceMedia = showAllUsbMedia ? filteredDeviceMedia : filteredDeviceMedia.slice(0, 100);

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Live Dock</h1>
          <p className="page-subtitle">
            {settings.auto_backup_enabled
              ? "Auto-backup is active. Plug in an Insta360 or DJI Action camera via USB to copy media and keep card originals intact."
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
              Plug in your Insta360 or DJI Action via USB-C and switch the camera to File Transfer or U-Disk mode. You can also test backup rules right now using a local media folder.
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
        return (
          <section key={job.id} className="section-block panel" aria-labelledby={`active-transfer-${job.id}`}>
            <div className="device-top" style={{ marginBottom: 12 }}>
              <div>
                <h2 id={`active-transfer-${job.id}`} className="section-heading" style={{ marginBottom: 2 }}>
                  Active Transfer: {cameraDisplayName(job.camera_type)}
                </h2>
                <div className="device-meta">
                  {matchedLive ? `${matchedLive.file_name} to ${matchedLive.destination}` : job.device_label}
                </div>
              </div>
              <button type="button" className="btn btn-sm btn-danger" onClick={() => handleCancelJob(job.id)}>
                Stop Transfer
              </button>
            </div>
            <div className="progress-track" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
              <div className="progress-fill" style={{ width: `${pct}%` }} />
            </div>
            <div className="device-metrics tabular" style={{ marginTop: 12 }}>
              <div>
                <strong>{pct}%</strong>
                <span>Progress</span>
              </div>
              <div>
                <strong>
                  {formatBytes(job.transferred_bytes)} / {formatBytes(job.total_bytes)}
                </strong>
                <span>Transferred</span>
              </div>
              <div>
                <strong>{formatSpeed(job.speed_bps)}</strong>
                <span>Speed</span>
              </div>
              <div>
                <strong>
                  {job.completed_files + job.skipped_files} / {job.total_files}
                </strong>
                <span>Files processed</span>
              </div>
              {job.failed_files > 0 ? (
                <div>
                  <strong>{job.failed_files}</strong>
                  <span>Failed</span>
                </div>
              ) : null}
            </div>
          </section>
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
          {ingestError ? (
            <div className="inline-banner error" role="alert">
              <IconAlert />
              <span>{ingestError}</span>
            </div>
          ) : null}
          <div className="field">
            <label htmlFor="ingest-folder-path">Folder path</label>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                id="ingest-folder-path"
                className="input mono"
                style={{ flex: 1, minWidth: 0 }}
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
              <option value="Insta360">Insta360</option>
              <option value="DJI_Action">DJI Action</option>
              <option value="USB_Camera">Generic USB Camera</option>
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
            ? `${cameraDisplayName(browseDevice.camera_type)} Media (${browseDevice.drive_id.length === 1 ? `${browseDevice.drive_id}:` : browseDevice.label})`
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
            <div className="segmented-control" role="tablist" aria-label="Filter camera media" style={{ marginBottom: 14 }}>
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
                All ({deviceMedia.length})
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
                Clips ({deviceMedia.filter((m) => m.media_type === "video").length})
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
                Images ({deviceMedia.filter((m) => m.media_type === "image").length})
              </button>
            </div>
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
                    </div>
                  </article>
                );
              })}
            </div>
            {filteredDeviceMedia.length > visibleDeviceMedia.length ? (
              <div style={{ marginTop: 14 }}>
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
