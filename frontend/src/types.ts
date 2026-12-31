export type ViewId = "dock" | "destinations" | "cloud" | "history" | "settings";

export type ThemeMode = "dark" | "light";

export type GlassMaterial = "mica" | "mica_alt" | "acrylic" | "solid";

export interface ConnectedDevice {
  drive_id: string;
  root_path: string;
  label: string;
  volume_serial: string;
  camera_type: string;
  drive_type: string;
  total_files: number;
  total_bytes: number;
  proxy_count: number;
  paired_groups: number;
  free_bytes: number | null;
  total_disk_bytes: number | null;
  mtp_only: boolean;
  guidance: string | null;
  ignored: boolean;
}

export interface Destination {
  id: string;
  name: string;
  provider: string;
  remote_name: string | null;
  target_path: string;
  enabled: boolean;
  deleted: boolean;
  last_status: string | null;
  last_checked_at: string | null;
  free_bytes: number | null;
  total_bytes: number | null;
  created_at: string;
}

export interface DestinationTestResult {
  ok: boolean;
  message: string;
  free_bytes: number | null;
  total_bytes: number | null;
  latency_ms: number;
}

export interface BackupJob {
  id: string;
  source_type: string;
  camera_type: string;
  device_label: string;
  source_path: string;
  volume_serial: string | null;
  status: string;
  total_files: number;
  completed_files: number;
  skipped_files: number;
  failed_files: number;
  total_bytes: number;
  transferred_bytes: number;
  speed_bps: number;
  started_at: string;
  finished_at: string | null;
  error_message: string | null;
}

export interface BackupItem {
  id: number;
  job_id: string;
  destination_id: string;
  destination_name: string;
  camera_type: string;
  source_path: string;
  relative_path: string;
  file_name: string;
  capture_date: string;
  file_size: number;
  mtime_ns: number;
  fast_hash: string;
  remote_path: string;
  status: string;
  bytes_transferred: number;
  error_message: string | null;
  updated_at: string;
}

export interface Settings {
  auto_backup_enabled: boolean;
  folder_template: "{camera}/{date}" | "{date}/{camera}" | "{camera}" | "{date}";
  include_proxies: boolean;
  include_telemetry_raw: boolean;
  rclone_transfers: number;
  bandwidth_limit_mbps: number;
  ignored_volumes: string[];
  custom_camera_rules: Array<{
    volume_label_contains?: string;
    folder_contains?: string;
    camera_type: string;
  }>;
  auto_check_updates: boolean;
  last_update_check_at?: string | null;
}

export type UpdateState =
  | "idle"
  | "checking"
  | "up_to_date"
  | "available"
  | "downloading"
  | "verifying"
  | "installing"
  | "downloaded"
  | "error";

export interface UpdateStatus {
  current_version: string;
  status: UpdateState;
  update_available: boolean;
  latest_version: string | null;
  release_url: string | null;
  release_notes: string | null;
  published_at: string | null;
  asset_name: string | null;
  asset_size: number;
  bytes_done: number;
  total_bytes: number;
  percent: number;
  sha256_verified: boolean;
  downloaded_path: string | null;
  install_mode: "self_replace_win" | "self_replace_mac" | "download_only";
  auto_check_updates: boolean;
  last_checked_at: string | null;
  error: string | null;
}

export interface AutostartStatus {
  supported: boolean;
  enabled: boolean;
  command: string;
  platform?: string;
  error?: string;
}

export interface LedgerTotals {
  files: number;
  bytes: number;
}

export interface AppState {
  version: string;
  uptime_seconds: number;
  devices: ConnectedDevice[];
  destinations: Destination[];
  jobs: BackupJob[];
  settings: Settings;
  autostart: AutostartStatus;
  ledger_totals: LedgerTotals;
  rclone_available: boolean;
  instapi360_available: boolean;
  update_status?: UpdateStatus;
}

export interface CloudStatus {
  binary_available: boolean;
  authenticated: boolean;
  account: string | null;
  browser_path: string | null;
  staging_dir?: string;
  staging_free_bytes?: number | null;
  message: string;
}

export interface CloudClip {
  media_id: string;
  size_text: string;
  approx_bytes: number;
  part_count: number;
  name: string;
  media_type?: "image" | "video";
  capture_date?: string;
  has_thumbnail?: boolean;
  thumbnail_url?: string | null;
}

export interface CloudPart {
  file_name: string;
  size: number;
  md5: string | null;
}

export interface CloudPartsResponse {
  media_id: string;
  region: string;
  media_type: "image" | "video";
  total_bytes: number;
  parts: CloudPart[];
  thumbnail_url: string | null;
  preview_url: string | null;
  preview_kind: "image" | "video" | null;
}

export interface CloudPreviewResponse extends CloudPartsResponse {
  cached: boolean;
}

export interface DeviceMediaItem {
  relative_path: string;
  file_name: string;
  media_type: "image" | "video";
  file_size: number;
  capture_date: string;
  is_proxy: boolean;
  thumbnail_url: string;
  preview_url: string;
}

export interface ToastMessage {
  id: string;
  level: "info" | "success" | "warning" | "error";
  title: string;
  message?: string;
  undoLabel?: string;
  onUndo?: () => void;
}

export interface LiveItemProgress {
  job_id: string;
  item_id: number;
  file_name: string;
  destination: string;
  status: string;
  bytes_done: number;
  total_bytes: number;
  speed_bps: number;
  error?: string;
}
