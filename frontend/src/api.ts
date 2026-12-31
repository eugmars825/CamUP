import type {
  AppState,
  AutostartStatus,
  BackupItem,
  BackupJob,
  CloudClip,
  CloudPartsResponse,
  CloudPreviewResponse,
  CloudStatus,
  ConnectedDevice,
  Destination,
  DestinationTestResult,
  DeviceMediaItem,
  GlassMaterial,
  LedgerTotals,
  Settings,
  ThemeMode,
  UpdateStatus,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-CamUP-Client": "1",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // Keep status text fallback when response body is not JSON.
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  getState: () => request<AppState>("/api/state"),

  pickFolder: () => request<{ path: string }>("/api/system/pick-folder", { method: "POST" }),

  rescanDevices: () => request<{ devices: ConnectedDevice[] }>("/api/devices/rescan", { method: "POST" }),

  backupDevice: (driveId: string) =>
    request<{ job: BackupJob }>(`/api/devices/${encodeURIComponent(driveId)}/backup`, { method: "POST" }),

  ignoreDevice: (driveId: string) =>
    request<{ settings: Settings; devices: ConnectedDevice[] }>(
      `/api/devices/${encodeURIComponent(driveId)}/ignore`,
      { method: "POST" }
    ),

  ingestFolder: (payload: {
    folder_path: string;
    camera_type?: string;
    label?: string;
    start_backup: boolean;
  }) =>
    request<{
      job?: BackupJob;
      scanned_files?: number;
      scan?: {
        root_path: string;
        camera_type: string;
        device_label: string;
        total_files: number;
        total_bytes: number;
        proxy_count: number;
        paired_groups: number;
      };
    }>("/api/ingest/folder", { method: "POST", body: JSON.stringify(payload) }),

  listDestinations: () => request<{ destinations: Destination[] }>("/api/destinations"),

  listRcloneRemotes: () => request<{ remotes: string[] }>("/api/destinations/rclone-remotes"),

  createDestination: (payload: {
    name: string;
    provider: string;
    remote_name?: string;
    target_path: string;
    enabled: boolean;
    params?: Record<string, string>;
    create_rclone_remote?: boolean;
  }) =>
    request<{ destination: Destination; oauth_status: string | null }>("/api/destinations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateDestination: (id: string, payload: Partial<Pick<Destination, "name" | "target_path" | "enabled">>) =>
    request<{ destination: Destination }>(`/api/destinations/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteDestination: (id: string) =>
    request<{ deleted: boolean; destination: Destination }>(`/api/destinations/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  restoreDestination: (id: string) =>
    request<{ destination: Destination }>(`/api/destinations/${encodeURIComponent(id)}/restore`, {
      method: "POST",
    }),

  testDestination: (id: string) =>
    request<{ result: DestinationTestResult; destination: Destination }>(
      `/api/destinations/${encodeURIComponent(id)}/test`,
      { method: "POST" }
    ),

  cancelJob: (jobId: string) =>
    request<{ canceling: boolean }>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" }),

  retryJob: (jobId: string) =>
    request<{ job: BackupJob }>(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: "POST" }),

  getHistory: (params: {
    q?: string;
    camera?: string;
    destination_id?: string;
    status?: string;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.camera) qs.set("camera", params.camera);
    if (params.destination_id) qs.set("destination_id", params.destination_id);
    if (params.status) qs.set("status", params.status);
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    if (params.offset !== undefined) qs.set("offset", String(params.offset));
    return request<{ items: BackupItem[]; total: number; ledger_totals: LedgerTotals }>(
      `/api/history?${qs.toString()}`
    );
  },

  updateSettings: (payload: Partial<Settings>) =>
    request<{ settings: Settings }>("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  setAutostart: (enabled: boolean) =>
    request<{ autostart: AutostartStatus }>("/api/settings/autostart", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),

  getUpdateStatus: () => request<UpdateStatus>("/api/updates/status"),

  checkForUpdates: () => request<UpdateStatus>("/api/updates/check", { method: "POST" }),

  installUpdate: (install: boolean) =>
    request<UpdateStatus>("/api/updates/install", {
      method: "POST",
      body: JSON.stringify({ install }),
    }),

  setWindowAppearance: (payload: { theme: ThemeMode; material: GlassMaterial }) =>
    request<{
      applied: boolean;
      native_backdrop: boolean;
      custom_chrome?: boolean;
      maximized?: boolean;
      platform: string;
      theme: string;
      material: string;
    }>("/api/window/appearance", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  controlWindow: (
    action:
      | "minimize"
      | "toggle_maximize"
      | "close"
      | "drag"
      | "resize_top"
      | "resize_top_left"
      | "resize_top_right"
  ) =>
    request<{
      ok: boolean;
      action: string;
      maximized: boolean;
    }>("/api/window/control", {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  getCloudStatus: () => request<CloudStatus>("/api/cloud/insta360/status"),

  startCloudLogin: () =>
    request<{ started: boolean; browser_path: string }>("/api/cloud/insta360/login", { method: "POST" }),

  listCloudClips: (region: string) =>
    request<{
      region: string;
      clips: CloudClip[];
      video_count?: number;
      image_count?: number;
      errors: string[];
    }>(`/api/cloud/insta360/clips?region=${encodeURIComponent(region)}`),

  getCloudParts: (mediaId: string, region: string, signal?: AbortSignal) =>
    request<CloudPartsResponse>(
      `/api/cloud/insta360/parts/${encodeURIComponent(mediaId)}?region=${encodeURIComponent(region)}`,
      { signal }
    ),

  generateCloudPreview: (mediaId: string, region: string, signal?: AbortSignal) =>
    request<CloudPreviewResponse>(
      `/api/cloud/insta360/preview/${encodeURIComponent(mediaId)}?region=${encodeURIComponent(region)}`,
      { method: "POST", signal }
    ),

  cancelCloudPreview: (mediaId: string) =>
    request<{ canceled: boolean }>(
      `/api/cloud/insta360/preview/${encodeURIComponent(mediaId)}/cancel`,
      { method: "POST" }
    ),

  getDeviceMedia: (driveId: string) =>
    request<{
      drive_id: string;
      camera_type: string;
      items: DeviceMediaItem[];
      video_count: number;
      image_count: number;
    }>(`/api/devices/${encodeURIComponent(driveId)}/media`),

  startCloudTransfer: (payload: {
    destination_id?: string;
    region: string;
    layout: "Flat" | "ByMediaId";
    target_folder?: string;
    dry_run: boolean;
  }) =>
    request<{
      dry_run: boolean;
      job?: BackupJob;
      region: string;
      clip_count: number;
      destination?: string;
      target_folder?: string;
    }>("/api/cloud/insta360/transfer", { method: "POST", body: JSON.stringify(payload) }),
};
