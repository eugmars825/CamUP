import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { formatBytes, formatTimestamp, statusLabel } from "../format";
import type { Destination } from "../types";
import { IconAlert, IconCheck, IconEdit, IconPlus, IconTrash } from "../components/Icons";
import { Modal } from "../components/Modal";

interface DestinationsViewProps {
  destinations: Destination[];
  onRefresh: () => Promise<void>;
  onNotify: (
    level: "info" | "success" | "warning" | "error",
    title: string,
    message?: string,
    undo?: { label: string; action: () => void }
  ) => void;
}

const PROVIDER_LABELS: Record<string, string> = {
  local: "Local / External / NAS Folder",
  drive: "Google Drive",
  onedrive: "Microsoft OneDrive",
  dropbox: "Dropbox",
  s3: "Amazon S3 / Cloudflare R2",
  b2: "Backblaze B2",
  sftp: "SFTP Server",
  webdav: "WebDAV Server",
};

interface ParamFieldDef {
  key: string;
  label: string;
  placeholder: string;
  type?: "text" | "password";
  required?: boolean;
}

const PROVIDER_PARAM_FIELDS: Record<string, ParamFieldDef[]> = {
  s3: [
    { key: "provider", label: "S3 provider", placeholder: "AWS or Cloudflare", required: true },
    { key: "access_key_id", label: "Access key ID", placeholder: "AKIA...", required: true },
    { key: "secret_access_key", label: "Secret access key", placeholder: "Secret key", type: "password", required: true },
    { key: "region", label: "Region", placeholder: "us-east-1 or auto" },
    { key: "endpoint", label: "Endpoint (optional)", placeholder: "https://..." },
  ],
  b2: [
    { key: "account", label: "Account / Key ID", placeholder: "B2 key ID", required: true },
    { key: "key", label: "Application key", placeholder: "B2 application key", type: "password", required: true },
  ],
  sftp: [
    { key: "host", label: "Host", placeholder: "nas.example.local", required: true },
    { key: "port", label: "Port", placeholder: "22" },
    { key: "user", label: "Username", placeholder: "backup", required: true },
    { key: "pass", label: "Password", placeholder: "Password", type: "password" },
  ],
  webdav: [
    { key: "url", label: "Server URL", placeholder: "https://dav.example.com", required: true },
    { key: "vendor", label: "Vendor (optional)", placeholder: "other / nextcloud / owncloud" },
    { key: "user", label: "Username", placeholder: "user", required: true },
    { key: "pass", label: "Password", placeholder: "Password", type: "password" },
  ],
};

export function DestinationsView({ destinations, onRefresh, onNotify }: DestinationsViewProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [editingDest, setEditingDest] = useState<Destination | null>(null);
  const [rcloneRemotes, setRcloneRemotes] = useState<string[]>([]);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testMessages, setTestMessages] = useState<Record<string, { ok: boolean; text: string }>>({});

  const [name, setName] = useState("");
  const [provider, setProvider] = useState("local");
  const [remoteName, setRemoteName] = useState("");
  const [targetPath, setTargetPath] = useState("");
  const [createRemote, setCreateRemote] = useState(false);
  const [params, setParams] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!modalOpen || editingDest) return;
    api
      .listRcloneRemotes()
      .then((res) => setRcloneRemotes(res.remotes))
      .catch(() => setRcloneRemotes([]));
  }, [modalOpen, editingDest]);

  const openAddModal = () => {
    setEditingDest(null);
    setName("");
    setProvider("local");
    setRemoteName("");
    setTargetPath("");
    setCreateRemote(false);
    setParams({});
    setFormError(null);
    setModalOpen(true);
  };

  const openEditModal = (dest: Destination) => {
    setEditingDest(dest);
    setName(dest.name);
    setProvider(dest.provider);
    setRemoteName(dest.remote_name || "");
    setTargetPath(dest.target_path);
    setCreateRemote(false);
    setParams({});
    setFormError(null);
    setModalOpen(true);
  };

  const closeModal = () => {
    setModalOpen(false);
    setEditingDest(null);
    setFormError(null);
  };

  const handleToggle = async (dest: Destination) => {
    try {
      await api.updateDestination(dest.id, { enabled: !dest.enabled });
      await onRefresh();
    } catch (err) {
      onNotify("error", "Toggle failed", err instanceof Error ? err.message : "Could not update destination.");
    }
  };

  const handleTest = async (dest: Destination) => {
    setTestingId(dest.id);
    try {
      const res = await api.testDestination(dest.id);
      setTestMessages((prev) => ({
        ...prev,
        [dest.id]: {
          ok: res.result.ok,
          text: `${res.result.message} (${res.result.latency_ms} ms)`,
        },
      }));
      await onRefresh();
    } catch (err) {
      setTestMessages((prev) => ({
        ...prev,
        [dest.id]: { ok: false, text: err instanceof Error ? err.message : "Test failed." },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const handleDelete = async (dest: Destination) => {
    try {
      await api.deleteDestination(dest.id);
      await onRefresh();
      onNotify("info", `Removed ${dest.name}`, "Removed from active fan-out list.", {
        label: "Undo",
        action: () => {
          api
            .restoreDestination(dest.id)
            .then(() => onRefresh())
            .catch(() => onNotify("error", "Restore failed", "Could not restore destination."));
        },
      });
    } catch (err) {
      onNotify("error", "Delete failed", err instanceof Error ? err.message : "Could not remove destination.");
    }
  };

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setFormError(null);
    if (!name.trim()) {
      setFormError("Destination name is required.");
      return;
    }
    if (!targetPath.trim()) {
      setFormError(provider === "local" ? "Local folder path is required." : "Remote folder path is required.");
      return;
    }

    if (editingDest) {
      setSaving(true);
      try {
        const res = await api.updateDestination(editingDest.id, {
          name: name.trim(),
          target_path: targetPath.trim(),
        });
        await onRefresh();
        closeModal();
        onNotify("success", "Destination updated", `${res.destination.name} saved.`);
      } catch (err) {
        setFormError(err instanceof Error ? err.message : "Could not update destination.");
      } finally {
        setSaving(false);
      }
      return;
    }

    if (provider !== "local" && !remoteName.trim()) {
      setFormError("Select or enter an rclone remote name.");
      return;
    }

    const paramFields = PROVIDER_PARAM_FIELDS[provider] || [];
    const cleanParams: Record<string, string> = {};
    if (provider !== "local" && createRemote && paramFields.length > 0) {
      for (const field of paramFields) {
        const val = (params[field.key] || "").trim();
        if (field.required && !val) {
          setFormError(`${field.label} is required when creating a new ${PROVIDER_LABELS[provider] || provider} remote.`);
          return;
        }
        if (val) {
          cleanParams[field.key] = val;
        }
      }
    }

    setSaving(true);
    try {
      const res = await api.createDestination({
        name: name.trim(),
        provider,
        remote_name: provider === "local" ? undefined : remoteName.trim(),
        target_path: targetPath.trim(),
        enabled: true,
        params: cleanParams,
        create_rclone_remote: provider !== "local" && createRemote,
      });
      await onRefresh();
      closeModal();
      if (res.oauth_status === "oauth_started") {
        onNotify("info", "Browser authorization opened", "Finish signing in so rclone can save the new remote.");
      } else {
        onNotify("success", "Destination added", `${res.destination.name} is ready for USB backups.`);
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not save destination.");
    } finally {
      setSaving(false);
    }
  };

  const paramFields = !editingDest && provider !== "local" && createRemote ? PROVIDER_PARAM_FIELDS[provider] || [] : [];

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Destinations</h1>
          <p className="page-subtitle">
            Every enabled target receives verified copies of incoming USB footage. Mix Google Drive, other rclone clouds, and local or NAS drives.
          </p>
        </div>
        <div className="header-actions">
          <button type="button" className="btn btn-primary" onClick={openAddModal}>
            <IconPlus />
            <span>Add Destination</span>
          </button>
        </div>
      </div>

      {destinations.length === 0 ? (
        <div className="panel empty-state">
          <h3>No backup destinations configured</h3>
          <p>
            Add your Google Drive rclone remote, another cloud target, or an external drive folder so CamUP knows where to copy camera footage.
          </p>
          <button type="button" className="btn btn-primary" onClick={openAddModal}>
            Add First Destination
          </button>
        </div>
      ) : (
        <div className="row-list">
          {destinations.map((dest) => {
            const msg = testMessages[dest.id];
            return (
              <div key={dest.id} className="registry-row">
                <div className="registry-main">
                  <div className="registry-title">
                    <span>{dest.name}</span>
                    <span className="status-tag">{PROVIDER_LABELS[dest.provider] || dest.provider}</span>
                    {dest.last_status ? (
                      <span className={`status-tag ${dest.last_status === "ok" ? "success" : "error"}`}>
                        {dest.last_status === "ok" ? <IconCheck /> : <IconAlert />}
                        {statusLabel(dest.last_status)}
                      </span>
                    ) : null}
                  </div>
                  <div className="registry-sub mono">
                    {dest.provider === "local"
                      ? dest.target_path
                      : `${dest.remote_name}:${dest.target_path}`}
                  </div>
                  <div className="registry-sub tabular">
                    {dest.free_bytes !== null
                      ? `${formatBytes(dest.free_bytes)} free`
                      : "Free space not checked yet"}
                    {dest.last_checked_at ? ` | Checked ${formatTimestamp(dest.last_checked_at)}` : ""}
                  </div>
                  {msg ? (
                    <div className="registry-sub" style={{ color: msg.ok ? "var(--status-success)" : "var(--status-error)" }}>
                      {msg.text}
                    </div>
                  ) : null}
                </div>

                <div className="registry-actions">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={dest.enabled}
                    aria-label={`Toggle ${dest.name}`}
                    className="switch"
                    onClick={() => handleToggle(dest)}
                  >
                    <span className="switch-thumb" />
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    aria-label={`Edit ${dest.name}`}
                    onClick={() => openEditModal(dest)}
                  >
                    <IconEdit />
                    <span>Edit</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={testingId === dest.id}
                    onClick={() => handleTest(dest)}
                  >
                    {testingId === dest.id ? "Testing..." : "Test Connection"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    aria-label={`Remove ${dest.name}`}
                    onClick={() => handleDelete(dest)}
                  >
                    <IconTrash />
                    <span>Remove</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={modalOpen}
        title={editingDest ? "Edit Backup Destination" : "Add Backup Destination"}
        onClose={closeModal}
      >
        <form onSubmit={handleSubmit}>
          {formError ? (
            <div className="inline-banner error" role="alert">
              <IconAlert />
              <span>{formError}</span>
            </div>
          ) : null}

          {!editingDest ? (
            <div className="field">
              <label htmlFor="dest-provider">Provider</label>
              <select
                id="dest-provider"
                className="select"
                value={provider}
                onChange={(ev) => {
                  const next = ev.target.value;
                  setProvider(next);
                  setTargetPath(next === "local" ? "" : "CamUP");
                  setParams({});
                }}
              >
                {Object.entries(PROVIDER_LABELS).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          <div className="field">
            <label htmlFor="dest-name">Display name</label>
            <input
              id="dest-name"
              className="input"
              type="text"
              placeholder={provider === "local" ? "Archive SSD" : "Google Drive Backup"}
              value={name}
              onChange={(ev) => setName(ev.target.value)}
              required
            />
          </div>

          {!editingDest && provider !== "local" ? (
            <>
              <div className="field">
                <label htmlFor="dest-remote">rclone remote name</label>
                <input
                  id="dest-remote"
                  className="input mono"
                  type="text"
                  list="rclone-remotes-list"
                  placeholder="gdrive"
                  value={remoteName}
                  onChange={(ev) => setRemoteName(ev.target.value)}
                  required
                />
                <datalist id="rclone-remotes-list">
                  {rcloneRemotes.map((r) => (
                    <option key={r} value={r} />
                  ))}
                </datalist>
                <span className="field-hint">
                  {rcloneRemotes.length > 0
                    ? `Existing remotes: ${rcloneRemotes.join(", ")}`
                    : "No existing rclone remotes detected."}
                </span>
              </div>
              <div className="field">
                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={createRemote}
                    onChange={(ev) => setCreateRemote(ev.target.checked)}
                  />
                  <span>Run rclone setup for a new remote</span>
                </label>
              </div>
              {paramFields.length > 0 ? (
                <div className="provider-params-grid">
                  {paramFields.map((field) => (
                    <div key={field.key} className="field" style={{ marginBottom: 0 }}>
                      <label htmlFor={`dest-param-${field.key}`}>
                        {field.label}
                        {field.required ? " *" : ""}
                      </label>
                      <input
                        id={`dest-param-${field.key}`}
                        className="input mono"
                        type={field.type || "text"}
                        placeholder={field.placeholder}
                        value={params[field.key] || ""}
                        onChange={(ev) =>
                          setParams((prev) => ({
                            ...prev,
                            [field.key]: ev.target.value,
                          }))
                        }
                        required={field.required}
                        autoComplete="off"
                      />
                    </div>
                  ))}
                </div>
              ) : null}
            </>
          ) : null}

          <div className="field">
            <label htmlFor="dest-path">{provider === "local" ? "Local folder path" : "Remote folder path"}</label>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                id="dest-path"
                className="input mono"
                style={{ flex: 1, minWidth: 0 }}
                type="text"
                placeholder={provider === "local" ? "D:\\Backups\\CamUP" : "CamUP"}
                value={targetPath}
                onChange={(ev) => setTargetPath(ev.target.value)}
                required
              />
              {provider === "local" ? (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    api
                      .pickFolder()
                      .then((res) => {
                        if (res.path) setTargetPath(res.path);
                      })
                      .catch(() => onNotify("error", "Browse failed", "Could not open folder picker."));
                  }}
                >
                  Browse
                </button>
              ) : null}
            </div>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn" onClick={closeModal}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving..." : editingDest ? "Save Changes" : "Save Destination"}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
