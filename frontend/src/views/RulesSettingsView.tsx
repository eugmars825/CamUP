import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { previewFolderPath } from "../format";
import type { AutostartStatus, Settings } from "../types";
import { IconCheck } from "../components/Icons";

interface RulesSettingsViewProps {
  settings: Settings;
  autostart: AutostartStatus;
  onUpdated: (settings: Settings) => void;
  onAutostartUpdated: (autostart: AutostartStatus) => void;
  onNotify: (level: "info" | "success" | "warning" | "error", title: string, message?: string) => void;
}

export function RulesSettingsView({
  settings,
  autostart,
  onUpdated,
  onAutostartUpdated,
  onNotify,
}: RulesSettingsViewProps) {
  const [draft, setDraft] = useState<Settings>(settings);
  const [saving, setSaving] = useState(false);
  const [startupBusy, setStartupBusy] = useState(false);

  const isDirty =
    draft.auto_backup_enabled !== settings.auto_backup_enabled ||
    draft.folder_template !== settings.folder_template ||
    draft.include_proxies !== settings.include_proxies ||
    draft.include_telemetry_raw !== settings.include_telemetry_raw ||
    Number(draft.rclone_transfers) !== Number(settings.rclone_transfers) ||
    Number(draft.bandwidth_limit_mbps) !== Number(settings.bandwidth_limit_mbps);

  useEffect(() => {
    if (!isDirty) {
      setDraft(settings);
    }
  }, [settings, isDirty]);

  const handleSave = async (ev: FormEvent) => {
    ev.preventDefault();
    setSaving(true);
    try {
      const res = await api.updateSettings({
        auto_backup_enabled: draft.auto_backup_enabled,
        folder_template: draft.folder_template,
        include_proxies: draft.include_proxies,
        include_telemetry_raw: draft.include_telemetry_raw,
        rclone_transfers: Number(draft.rclone_transfers),
        bandwidth_limit_mbps: Number(draft.bandwidth_limit_mbps),
      });
      onUpdated(res.settings);
      setDraft(res.settings);
      onNotify("success", "Rules saved", "Updated settings apply immediately to incoming USB cameras.");
    } catch (err) {
      onNotify("error", "Save failed", err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  };

  const isMac = autostart.platform === "darwin";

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
            Control USB plug-in behavior, folder organization, companion files, and Windows tray startup.
          </p>
        </div>
      </div>

      <form className="panel" onSubmit={handleSave}>
        <div className="settings-row">
          <div className="settings-copy">
            <h3>Auto-backup on USB plug-in</h3>
            <p>Start copying media automatically as soon as an Insta360, DJI Action, or DCIM volume mounts. Originals always stay on the card.</p>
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
          <div className="settings-copy" style={{ flex: 1 }}>
            <h3>Folder organization template</h3>
            <p>Exact original filenames (including paired _00_.insv, _10_.insv, and .lrv files) are preserved so editing apps stitch clips accurately.</p>
            <div className="path-preview mono">
              {previewFolderPath(draft.folder_template, "Insta360", "2026-12-21")}
            </div>
          </div>
          <div style={{ minWidth: 220 }}>
            <label htmlFor="folder-template-select" className="sr-only">
              Folder template
            </label>
            <select
              id="folder-template-select"
              className="select"
              style={{ width: "100%" }}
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
            <h3>Include proxy videos (.LRV, .LRF)</h3>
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
            <h3>Include telemetry and RAW sidecars (.SRT, .DNG)</h3>
            <p>Copy DJI subtitle telemetry logs and uncompressed RAW photos alongside MP4 videos.</p>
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
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <div className="field" style={{ marginBottom: 0, width: 120 }}>
              <label htmlFor="rclone-transfers">Transfers</label>
              <input
                id="rclone-transfers"
                className="input tabular"
                type="number"
                min={1}
                max={16}
                value={draft.rclone_transfers}
                onChange={(ev) =>
                  setDraft((prev) => ({
                    ...prev,
                    rclone_transfers: Math.max(1, Math.min(16, Number(ev.target.value) || 1)),
                  }))
                }
              />
            </div>
            <div className="field" style={{ marginBottom: 0, width: 140 }}>
              <label htmlFor="bw-limit">Max Mbps (0 = off)</label>
              <input
                id="bw-limit"
                className="input tabular"
                type="number"
                min={0}
                max={10000}
                value={draft.bandwidth_limit_mbps}
                onChange={(ev) =>
                  setDraft((prev) => ({
                    ...prev,
                    bandwidth_limit_mbps: Math.max(0, Number(ev.target.value) || 0),
                  }))
                }
              />
            </div>
          </div>
        </div>

        <div className="dirty-actions">
          {isDirty ? (
            <>
              <span className="status-tag warning">Unsaved changes</span>
              <button
                type="button"
                className="btn"
                disabled={saving}
                onClick={() => setDraft(settings)}
              >
                Discard
              </button>
            </>
          ) : null}
          <button type="submit" className="btn btn-primary" disabled={saving}>
            <IconCheck />
            <span>{saving ? "Saving..." : "Save Rules"}</span>
          </button>
        </div>
      </form>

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
