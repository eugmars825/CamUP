export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return "Unknown";
  if (bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return idx === 0 ? `${Math.round(val)} B` : `${val.toFixed(val >= 100 ? 0 : 1)} ${units[idx]}`;
}

export function formatSpeed(bytesPerSec: number): string {
  if (!bytesPerSec || bytesPerSec <= 0) return "0 B/s";
  return `${formatBytes(bytesPerSec)}/s`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  return dt.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function statusLabel(status: string): string {
  switch (status) {
    case "running":
      return "Copying";
    case "downloading":
      return "Downloading";
    case "copying":
      return "Copying";
    case "verified":
      return "Verified";
    case "skipped":
      return "Skipped";
    case "completed":
      return "Completed";
    case "completed_with_errors":
      return "Completed with errors";
    case "paused_disconnected":
      return "Disconnected";
    case "canceled":
      return "Canceled";
    case "failed":
      return "Failed";
    case "ok":
      return "Connected";
    case "error":
      return "Error";
    default:
      return status.replace(/_/g, " ");
  }
}

export function cameraDisplayName(cameraType: string): string {
  if (cameraType === "DJI_Action") return "DJI Action";
  if (cameraType === "USB_Camera") return "USB Camera";
  if (cameraType === "Insta360_Cloud") return "Insta360+ Cloud";
  return cameraType;
}

export function previewFolderPath(template: string, camera = "Insta360", date = "2026-12-21"): string {
  if (template === "{date}/{camera}") return `${date}/${camera}/VID_20261221_101500_00_001.insv`;
  if (template === "{camera}") return `${camera}/VID_20261221_101500_00_001.insv`;
  if (template === "{date}") return `${date}/VID_20261221_101500_00_001.insv`;
  return `${camera}/${date}/VID_20261221_101500_00_001.insv`;
}

export function formatDriveLabel(driveId: string, label?: string): string {
  return driveId.length === 1 ? `${driveId}:` : label || driveId;
}
