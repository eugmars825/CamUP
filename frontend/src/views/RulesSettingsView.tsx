import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import { formatBytes, previewFolderPath } from "../format";
import type { AutostartStatus, GlassMaterial, Settings, ThemeMode, UpdateStatus } from "../types";
import { IconCheck, IconClose, IconDownload, IconMoon, IconPlus, IconScan, IconSun } from "../components/Icons";
import { MaterialMenu } from "../components/MaterialMenu";

interface RulesSettingsViewProps {
  settings: Settings;
  autostart: AutostartStatus;
  updateStatus: UpdateStatus | null;
  onUpdateStatusChange: (status: UpdateStatus) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  material: GlassMaterial;
  onChangeMaterial: (next: GlassMaterial) => void;
  onUpdated: (settings: Settings) => void;
  onAutostartUpdated: (autostart: AutostartStatus) => void;
  onNotify: (level: "info" | "success" | "warning" | "error", title: string, message?: string) => void;
}

function clampTransfers(raw: string): number {
  const parsed = Number.parseInt(raw, 10);
  if (Number.isNaN(parsed)) return 1;
  return Math.max(1, Math.min(16, parsed));
}

function clampBandwidth(raw: string): number {
  const parsed = Number.parseInt(raw, 10);
  if (Number.isNaN(parsed)) return 0;
  return Math.max(0, Math.min(10000, parsed));
}

export function RulesSettingsView({
  settings,
  autostart,
  updateStatus,
  onUpdateStatusChange,
  theme,
  onToggleTheme,
  material,
  onChangeMaterial,
  onUpdated,
  onAutostartUpdated,
  onNotify,
}: RulesSettingsViewProps) {
  const [draft, setDraft] = useState<Settings>(settings);
  const [transferText, setTransferText] = useState(() => String(settings.rclone_transfers));
  const [bwText, setBwText] = useState(() => String(settings.bandwidth_limit_mbps));
  const [newRuleCamera, setNewRuleCamera] = useState("");
  const [newRuleLabel, setNewRuleLabel] = useState("");
  const [newRuleFolder, setNewRuleFolder] = useState("");
  const [ruleError, setRuleError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [startupBusy, setStartupBusy] = useState(false);
  const [updateBusy, setUpdateBusy] = useState(false);

  const parsedTransfers = clampTransfers(transferText);
  const parsedBandwidth = clampBandwidth(bwText);
  const rulesChanged =
    JSON.stringify(draft.custom_camera_rules ?? []) !== JSON.stringify(settings.custom_camera_rules ?? []);

  const isDirty =
    draft.auto_backup_enabled !== settings.auto_backup_enabled ||
    draft.folder_template !== settings.folder_template ||
    draft.include_proxies !== settings.include_proxies ||
    draft.include_telemetry_raw !== settings.include_telemetry_raw ||
    parsedTransfers !== Number(settings.rclone_transfers) ||
    parsedBandwidth !== Number(settings.bandwidth_limit_mbps) ||
    rulesChanged;

  const isDirtyRef = useRef(isDirty);
  isDirtyRef.current = isDirty;

  useEffect(() => {
    if (!isDirtyRef.current) {
      setDraft(settings);
      setTransferText(String(settings.rclone_transfers));
      setBwText(String(settings.bandwidth_limit_mbps));
    }
  }, [settings]);

  const handleSave = async (ev: FormEvent) => {
    ev.preventDefault();
    const nextTransfers = clampTransfers(transferText);
    const nextBandwidth = clampBandwidth(bwText);
    setTransferText(String(nextTransfers));
    setBwText(String(nextBandwidth));
    setSaving(true);
    try {
      const res = await api.updateSettings({
        auto_backup_enabled: draft.auto_backup_enabled,
        folder_template: draft.folder_template,
        include_proxies: draft.include_proxies,
        include_telemetry_raw: draft.include_telemetry_raw,
        rclone_transfers: nextTransfers,
        bandwidth_limit_mbps: nextBandwidth,
        custom_camera_rules: draft.custom_camera_rules ?? [],
      });
      onUpdated(res.settings);
      setDraft(res.settings);
      setTransferText(String(res.settings.rclone_transfers));
      setBwText(String(res.settings.bandwidth_limit_mbps));
      onNotify("success", "Rules saved", "Updated settings apply immediately to incoming USB cameras.");
    } catch (err) {
      onNotify("error", "Save failed", err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  };

  const handleDiscard = () => {
    setDraft(settings);
    setTransferText(String(settings.rclone_transfers));
    setBwText(String(settings.bandwidth_limit_mbps));
    setRuleError(null);
  };

  const handleAddRule = () => {
    const cam = newRuleCamera.trim();
    const label = newRuleLabel.trim();
    const folder = newRuleFolder.trim();
    if (!cam) {
      setRuleError("Enter a camera name for the rule.");
      return;
    }
    if (!label && !folder) {
      setRuleError("Provide a volume label match, a folder match, or both.");
      return;
    }
    setRuleError(null);
    const nextRule: Settings["custom_camera_rules"][number] = {
      camera_type: cam,
      ...(label ? { volume_label_contains: label } : {}),
      ...(folder ? { folder_contains: folder } : {}),
    };
    setDraft((prev) => ({
      ...prev,
      custom_camera_rules: [...(prev.custom_camera_rules ?? []), nextRule],
    }));
    setNewRuleCamera("");
    setNewRuleLabel("");
    setNewRuleFolder("");
  };

  const handleRemoveRule = (index: number) => {
    setDraft((prev) => ({
      ...prev,
      custom_camera_rules: (prev.custom_camera_rules ?? []).filter((_, idx) => idx !== index),
    }));
  };

  const isMac = autostart.platform === "darwin";
  const autoCheckUpdates = settings.auto_check_updates !== false;
  const isUpdateActive =
    updateBusy ||
    updateStatus?.status === "checking" ||
    updateStatus?.status === "downloading" ||
    updateStatus?.status === "verifying" ||
    updateStatus?.status === "installing";

  const handleToggleAutoCheckUpdates = async () => {
    try {
      const res = await api.updateSettings({ auto_check_updates: !autoCheckUpdates });
      onUpdated(res.settings);
      onNotify(
        "success",
        res.settings.auto_check_updates ? "Auto update scan enabled" : "Auto update scan paused",
        res.settings.auto_check_updates
          ? "CamUP will scan GitHub Releases in the background when launched."
          : "Use Scan for Updates anytime to check manually."
      );
    } catch (err) {
      onNotify("error", "Update setting failed", err instanceof Error ? err.message : "Could not save setting.");
    }
  };

  const handleCheckUpdates = async () => {
    setUpdateBusy(true);
    try {
      const status = await api.checkForUpdates();
      onUpdateStatusChange(status);
      if (status.update_available && status.latest_version) {
        onNotify("info", `CamUP v${status.latest_version} available`, "Click Download & Install to update.");
      } else if (status.status === "error") {
        onNotify("error", "Update check failed", status.error || "Could not reach GitHub Releases.");
      } else {
        onNotify("success", "CamUP is up to date", `Running v${status.current_version}.`);
      }
    } catch (err) {
      onNotify("error", "Update check failed", err instanceof Error ? err.message : "Could not check for updates.");
    } finally {
      setUpdateBusy(false);
    }
  };

  const handleInstallUpdate = async () => {
    if (!updateStatus) return;
    setUpdateBusy(true);
    try {
      const shouldInstall = updateStatus.install_mode !== "download_only";
      const status = await api.installUpdate(shouldInstall);
      onUpdateStatusChange(status);
      onNotify(
        "info",
        shouldInstall ? "Downloading update" : "Downloading installer",
        `Fetching ${status.asset_name || "release asset"} and verifying SHA-256.`
      );
    } catch (err) {
      onNotify("error", "Update install failed", err instanceof Error ? err.message : "Could not start update.");
    } finally {
      setUpdateBusy(false);
    }
  };

  const updateBadge = (() => {
    if (!updateStatus) return { label: "Not checked", tone: "neutral" };
    switch (updateStatus.status) {
      case "checking":
        return { label: "Scanning...", tone: "info" };
      case "available":
        return { label: `v${updateStatus.latest_version} available`, tone: "warning" };
      case "downloading":
        return { label: `Downloading ${updateStatus.percent}%`, tone: "info" };
      case "verifying":
        return { label: "Verifying SHA-256", tone: "info" };
      case "installing":
        return { label: "Installing & restarting", tone: "success" };
      case "downloaded":
        return { label: "Downloaded", tone: "success" };
      case "error":
        return { label: "Check failed", tone: "error" };
      case "up_to_date":
        return { label: "Up to date", tone: "success" };
      default:
        return { label: "Ready to scan", tone: "neutral" };
    }
  })();

  const handleAutostartToggle = async () => {
    setStartupBusy(true);
    try {
      const res = await api.setAutostart(!autostart.enabled);
      onAutostartUpdated(res.autostart);
      onNotify(
        "success",
        res.autostart.enabled
          ? isMac
            ? "macOS login startup enabled"
            : "Windows startup enabled"
          : isMac
            ? "macOS login startup disabled"
            : "Windows startup disabled",
        res.autostart.enabled
          ? isMac
            ? "CamUP will launch quietly when you log in."
            : "CamUP will start quietly in the tray when you sign in."
          : "CamUP will only run when launched manually."
      );
    } catch (err) {
      onNotify("error", "Startup toggle failed", err instanceof Error ? err.message : "Could not update startup setting.");
    } finally {
      setStartupBusy(false);
    }
  };

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Rules &amp; System</h1>
          <p className="page-subtitle">
            {isMac
              ? "Control USB plug-in behavior, folder organization, companion files, appearance, and macOS login startup."
              : "Control USB plug-in behavior, folder organization, companion files, appearance, and Windows tray startup."}
          </p>
        </div>
      </div>

      <form className="panel" onSubmit={handleSave} noValidate>
        <div className="settings-row">
          <div className="settings-copy">
            <h3>Auto-backup on USB plug-in</h3>
            <p>Start copying media automatically as soon as an Insta360, GoPro, DJI, Sony, Canon, Nikon, Fujifilm, or DCIM/M4ROOT volume mounts. Originals always stay on the card.</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={draft.auto_backup_enabled}
            aria-label="Toggle auto-backup on USB plug-in"
            className="switch"
            onClick={() => setDraft((prev) => ({ ...prev, auto_backup_enabled: !prev.auto_backup_enabled }))}
          >
            <span className="switch-thumb" />
          </button>
        </div>

        <div className="settings-row">
          <div className="settings-copy settings-copy-grow">
            <h3>Folder organization template</h3>
            <p>Exact original filenames (including paired _00_.insv, _10_.insv, and .lrv files) are preserved so editing apps stitch clips accurately.</p>
            <div className="path-preview mono">
              {previewFolderPath(draft.folder_template, "Insta360", "2026-12-21")}
            </div>
          </div>
          <div className="settings-select-col">
            <label htmlFor="folder-template-select" className="sr-only">
              Folder template
            </label>
            <select
              id="folder-template-select"
              className="select select-full"
              value={draft.folder_template}
              onChange={(ev) =>
                setDraft((prev) => ({
                  ...prev,
                  folder_template: ev.target.value as Settings["folder_template"],
                }))
              }
            >
              <option value="{camera}/{date}">Camera / Date (Recommended)</option>
              <option value="{date}/{camera}">Date / Camera</option>
              <option value="{camera}">Camera only</option>
              <option value="{date}">Date only</option>
            </select>
          </div>
        </div>

        <div className="settings-row">
          <div className="settings-copy">
            <h3>Include proxy videos (.LRV, .LRF, Sony SUB)</h3>
            <p>Keep low-resolution proxy files for fast mobile preview scrubbing alongside master clips.</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={draft.include_proxies}
            aria-label="Toggle proxy files backup"
            className="switch"
            onClick={() => setDraft((prev) => ({ ...prev, include_proxies: !prev.include_proxies }))}
          >
            <span className="switch-thumb" />
          </button>
        </div>

        <div className="settings-row">
          <div className="settings-copy">
            <h3>Include telemetry and RAW sidecars (.SRT, .XML, .THM, .DNG, .ARW, .CR3, .NEF, .RAF)</h3>
            <p>Copy camera subtitle logs, Catalyst gyro XML, thumbnails, and uncompressed RAW photos alongside master videos.</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={draft.include_telemetry_raw}
            aria-label="Toggle telemetry and RAW sidecars"
            className="switch"
            onClick={() => setDraft((prev) => ({ ...prev, include_telemetry_raw: !prev.include_telemetry_raw }))}
          >
            <span className="switch-thumb" />
          </button>
        </div>

        <div className="settings-row">
          <div className="settings-copy">
            <h3>Parallel cloud transfers and speed limit</h3>
            <p>Set bandwidth limit to 0 for full upload speed. Higher concurrency speeds up multi-part shoots.</p>
          </div>
          <div className="settings-num-group">
            <div className="field field-compact field-compact-sm">
              <label htmlFor="rclone-transfers">Transfers</label>
              <input
                id="rclone-transfers"
                className="input tabular"
                type="number"
                min={1}
                max={16}
                value={transferText}
                onChange={(ev) => setTransferText(ev.target.value)}
                onBlur={() => {
                  const clamped = clampTransfers(transferText);
                  setTransferText(String(clamped));
                  setDraft((prev) => ({ ...prev, rclone_transfers: clamped }));
                }}
              />
            </div>
            <div className="field field-compact field-compact-md">
              <label htmlFor="bw-limit">Max Mbps (0 = off)</label>
              <input
                id="bw-limit"
                className="input tabular"
                type="number"
                min={0}
                max={10000}
                value={bwText}
                onChange={(ev) => setBwText(ev.target.value)}
                onBlur={() => {
                  const clamped = clampBandwidth(bwText);
                  setBwText(String(clamped));
                  setDraft((prev) => ({ ...prev, bandwidth_limit_mbps: clamped }));
                }}
              />
            </div>
          </div>
        </div>

        <div className="settings-row settings-row-stack">
          <div className="settings-copy settings-copy-grow">
            <h3>Custom camera rules</h3>
            <p>Map any SD card volume label or folder name to your own camera folder name. Rules run before built-in brand detection.</p>
          </div>
          {(draft.custom_camera_rules ?? []).length > 0 ? (
            <ul className="custom-rules-list" aria-label="Configured custom camera rules">
              {(draft.custom_camera_rules ?? []).map((rule, idx) => (
                <li key={`${rule.camera_type}-${idx}`} className="custom-rule-chip">
                  <span className="custom-rule-name">{rule.camera_type}</span>
                  <span className="custom-rule-meta mono">
                    {[
                      rule.volume_label_contains ? `label:${rule.volume_label_contains}` : "",
                      rule.folder_contains ? `folder:${rule.folder_contains}` : "",
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    aria-label={`Remove rule ${rule.camera_type}`}
                    onClick={() => handleRemoveRule(idx)}
                  >
                    <IconClose />
                    <span>Remove</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="field-hint">No custom rules yet. Built-in profiles cover Insta360, GoPro, DJI, Sony, Canon, Nikon, Fujifilm, Panasonic, OM System, Ricoh, Leica, and Blackmagic.</p>
          )}
          <div className="custom-rule-form">
            <div className="field field-compact">
              <label htmlFor="custom-rule-camera">Camera name</label>
              <input
                id="custom-rule-camera"
                className="input"
                type="text"
                placeholder="Sony_FX3"
                value={newRuleCamera}
                onChange={(ev) => {
                  setNewRuleCamera(ev.target.value);
                  if (ruleError) setRuleError(null);
                }}
              />
            </div>
            <div className="field field-compact">
              <label htmlFor="custom-rule-label">Volume label contains</label>
              <input
                id="custom-rule-label"
                className="input mono"
                type="text"
                placeholder="FX3_CARD"
                value={newRuleLabel}
                onChange={(ev) => {
                  setNewRuleLabel(ev.target.value);
                  if (ruleError) setRuleError(null);
                }}
              />
            </div>
            <div className="field field-compact">
              <label htmlFor="custom-rule-folder">Folder contains</label>
              <input
                id="custom-rule-folder"
                className="input mono"
                type="text"
                placeholder="101FX3"
                value={newRuleFolder}
                onChange={(ev) => {
                  setNewRuleFolder(ev.target.value);
                  if (ruleError) setRuleError(null);
                }}
              />
            </div>
            <button type="button" className="btn btn-sm custom-rule-add-btn" onClick={handleAddRule}>
              <IconPlus />
              <span>Add Rule</span>
            </button>
          </div>
          {ruleError ? (
            <p className="field-hint text-status-error" role="alert">
              {ruleError}
            </p>
          ) : null}
        </div>

        <div className="dirty-actions">
          {isDirty ? (
            <>
              <span className="status-tag warning">Unsaved changes</span>
              <button
                type="button"
                className="btn"
                disabled={saving}
                onClick={handleDiscard}
              >
                Discard
              </button>
            </>
          ) : null}
          <button type="submit" className="btn btn-primary" disabled={!isDirty || saving}>
            <IconCheck />
            <span>{saving ? "Saving..." : "Save Rules"}</span>
          </button>
        </div>
      </form>

      <section className="section-block panel" aria-labelledby="appearance-heading">
        <h2 id="appearance-heading" className="section-heading">
          Appearance
        </h2>
        <div className="settings-row appearance-row">
          <div className="settings-copy">
            <h3>Color theme</h3>
            <p>Current mode: {theme === "dark" ? "Darkroom" : "Daylight"}. Applies immediately and persists across restarts.</p>
          </div>
          <div className="appearance-controls">
            <button
              type="button"
              className="btn"
              onClick={onToggleTheme}
            >
              {theme === "dark" ? <IconSun /> : <IconMoon />}
              <span>{theme === "dark" ? "Switch to Daylight" : "Switch to Darkroom"}</span>
            </button>
          </div>
        </div>
        <div className="settings-row appearance-row">
          <div className="settings-copy">
            <h3>Glass material</h3>
            <p>Choose window surface translucency between Mica, Mica Alt, Acrylic, and Solid studio.</p>
          </div>
          <div className="appearance-controls">
            <MaterialMenu
              value={material}
              onChange={onChangeMaterial}
              placement="down"
              id="settings-material-menu"
            />
          </div>
        </div>
      </section>

      <section className="section-block panel" aria-labelledby="updates-heading">
        <h2 id="updates-heading" className="section-heading">
          Software Updates
        </h2>
        <div className="settings-row">
          <div className="settings-copy">
            <h3>Automatically scan for new versions</h3>
            <p>Check GitHub Releases quietly when CamUP starts and alert you when a newer build is available.</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={autoCheckUpdates}
            aria-label="Toggle automatic update scan"
            className="switch"
            onClick={handleToggleAutoCheckUpdates}
          >
            <span className="switch-thumb" />
          </button>
        </div>

        <div className="settings-row settings-row-stack">
          <div className="update-header-row">
            <div className="settings-copy">
              <div className="update-title-line">
                <h3>Version {updateStatus ? `v${updateStatus.current_version}` : ""}</h3>
                <span className={`status-tag ${updateBadge.tone}`}>{updateBadge.label}</span>
              </div>
              <p className="update-meta">
                {updateStatus?.last_checked_at
                  ? `Last checked ${new Date(updateStatus.last_checked_at).toLocaleString()}`
                  : "Has not scanned GitHub Releases yet."}
                {updateStatus?.update_available && updateStatus.asset_name
                  ? ` · ${updateStatus.asset_name}${updateStatus.asset_size > 0 ? ` (${formatBytes(updateStatus.asset_size)})` : ""}`
                  : ""}
              </p>
            </div>
            <div className="update-actions">
              <button
                id="btn-check-updates"
                type="button"
                className="btn"
                disabled={isUpdateActive}
                onClick={handleCheckUpdates}
              >
                <IconScan />
                <span>{updateStatus?.status === "checking" ? "Scanning..." : "Scan for Updates"}</span>
              </button>
              {updateStatus?.update_available && updateStatus.asset_name ? (
                <button
                  id="btn-install-update"
                  type="button"
                  className="btn btn-primary"
                  disabled={isUpdateActive}
                  onClick={handleInstallUpdate}
                >
                  <IconDownload />
                  <span>
                    {updateStatus.install_mode === "download_only"
                      ? "Download Installer"
                      : "Download & Install"}
                  </span>
                </button>
              ) : null}
              {updateStatus?.release_url ? (
                <a
                  href={updateStatus.release_url}
                  target="_blank"
                  rel="noreferrer"
                  className="btn btn-sm"
                >
                  Release Notes
                </a>
              ) : null}
            </div>
          </div>

          {updateStatus?.update_available && updateStatus.release_notes ? (
            <p className="update-notes">{updateStatus.release_notes}</p>
          ) : null}

          {updateStatus &&
          (updateStatus.status === "downloading" || updateStatus.status === "verifying") ? (
            <div className="update-progress-wrap" aria-live="polite">
              <div className="update-progress-track">
                <div
                  className="update-progress-fill"
                  style={{
                    width: `${updateStatus.status === "verifying" ? 100 : Math.max(4, updateStatus.percent)}%`,
                  }}
                />
              </div>
              <span className="update-meta mono">
                {updateStatus.status === "verifying"
                  ? "Verifying SHA-256 checksum..."
                  : `${formatBytes(updateStatus.bytes_done)} / ${formatBytes(updateStatus.total_bytes || updateStatus.asset_size)} (${updateStatus.percent}%)`}
              </span>
            </div>
          ) : null}

          {updateStatus?.status === "downloaded" && updateStatus.downloaded_path ? (
            <div className="path-preview mono">
              {updateStatus.sha256_verified ? "SHA-256 verified · " : ""}
              {updateStatus.downloaded_path}
            </div>
          ) : null}

          {updateStatus?.status === "error" && updateStatus.error ? (
            <p className="field-hint text-status-error" role="alert">
              {updateStatus.error}
            </p>
          ) : null}
        </div>
      </section>

      <section className="section-block panel" aria-labelledby="windows-tray-heading">
        <div className="settings-row">
          <div className="settings-copy">
            <h3 id="windows-tray-heading">
              {isMac ? "Start CamUP quietly at macOS login" : "Start CamUP quietly in Windows tray"}
            </h3>
            <p>
              {isMac ? (
                <>
                  Creates a user LaunchAgent (<code className="mono">~/Library/LaunchAgents/com.camup.agent.plist</code>) so plugging in a camera triggers auto-backup after login.
                </>
              ) : (
                <>
                  Registers CamUP in your Windows user Startup key (<code className="mono">HKCU\...\Run\CamUP</code>) so plugging in a camera triggers auto-backup even without opening the app window.
                </>
              )}
            </p>
            {autostart.supported && autostart.command ? (
              <div className="path-preview mono">{autostart.command}</div>
            ) : null}
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={autostart.enabled}
            aria-label={isMac ? "Toggle start CamUP at macOS login" : "Toggle start CamUP with Windows"}
            className="switch"
            disabled={!autostart.supported || startupBusy}
            onClick={handleAutostartToggle}
          >
            <span className="switch-thumb" />
          </button>
        </div>
      </section>
    </div>
  );
}
