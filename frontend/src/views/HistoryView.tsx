import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { CAMERA_PROFILE_OPTIONS, cameraDisplayName, formatBytes, formatTimestamp, statusLabel } from "../format";
import type { BackupItem, Destination, LedgerTotals } from "../types";
import { IconAlert, IconCheck, IconCopy, IconDownload, IconLedger } from "../components/Icons";

interface HistoryViewProps {
  destinations: Destination[];
  onNavigateDock: () => void;
  onNotify?: (level: "info" | "success" | "warning" | "error", title: string, message?: string) => void;
}

const PAGE_SIZE = 200;

export function HistoryView({ destinations, onNavigateDock, onNotify }: HistoryViewProps) {
  const [items, setItems] = useState<BackupItem[]>([]);
  const [total, setTotal] = useState(0);
  const [ledgerTotals, setLedgerTotals] = useState<LedgerTotals>({ files: 0, bytes: 0 });
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [q, setQ] = useState("");
  const [camera, setCamera] = useState("");
  const [destId, setDestId] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [copiedId, setCopiedId] = useState<number | null>(null);

  const fetchHistory = useCallback(
    async (offset = 0, append = false) => {
      if (append) {
        setLoadingMore(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const res = await api.getHistory({
          q,
          camera,
          destination_id: destId,
          status: statusFilter,
          limit: PAGE_SIZE,
          offset,
        });
        setItems((prev) => (append ? [...prev, ...res.items] : res.items));
        setTotal(res.total);
        setLedgerTotals(res.ledger_totals);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load backup history.");
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [q, camera, destId, statusFilter]
  );

  useEffect(() => {
    fetchHistory(0, false);
  }, [fetchHistory]);

  const handleCopyPath = async (item: BackupItem) => {
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(item.remote_path);
        copied = true;
      }
    } catch {
      copied = false;
    }
    if (!copied) {
      try {
        const textarea = document.createElement("textarea");
        textarea.value = item.remote_path;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        copied = document.execCommand("copy");
        document.body.removeChild(textarea);
      } catch {
        copied = false;
      }
    }
    if (!copied) {
      onNotify?.("error", "Copy failed", "Clipboard access was blocked.");
      return;
    }
    setCopiedId(item.id);
    window.setTimeout(() => {
      setCopiedId((cur) => (cur === item.id ? null : cur));
    }, 1600);
  };

  const exportParams = new URLSearchParams();
  if (q) exportParams.set("q", q);
  if (camera) exportParams.set("camera", camera);
  if (destId) exportParams.set("destination_id", destId);
  if (statusFilter) exportParams.set("status", statusFilter);
  const exportHref = `/api/history/export.csv?${exportParams.toString()}`;

  return (
    <div className="view-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Backup History</h1>
          <p className="page-subtitle tabular">
            {ledgerTotals.files} unique verified file(s) ({formatBytes(ledgerTotals.bytes)}) tracked in the local deduplication ledger.
          </p>
        </div>
        <div className="header-actions">
          <a className="btn" href={exportHref} download="camup_backup_history.csv">
            <IconDownload />
            <span>Export CSV</span>
          </a>
        </div>
      </div>

      <div className="filters-bar">
        <label htmlFor="history-search" className="sr-only">
          Search files
        </label>
        <input
          id="history-search"
          className="input input-clip-filter"
          type="search"
          placeholder="Search filename, path, or date"
          value={q}
          onChange={(ev) => setQ(ev.target.value)}
        />

        <label htmlFor="history-camera" className="sr-only">
          Filter by camera
        </label>
        <select id="history-camera" className="select" value={camera} onChange={(ev) => setCamera(ev.target.value)}>
          <option value="">All cameras</option>
          {CAMERA_PROFILE_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.value === "USB_Camera" ? "USB Camera" : opt.label}
            </option>
          ))}
          <option value="Insta360_Cloud">Insta360+ Cloud</option>
        </select>

        <label htmlFor="history-dest" className="sr-only">
          Filter by destination
        </label>
        <select id="history-dest" className="select" value={destId} onChange={(ev) => setDestId(ev.target.value)}>
          <option value="">All destinations</option>
          {destinations.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>

        <label htmlFor="history-status" className="sr-only">
          Filter by status
        </label>
        <select
          id="history-status"
          className="select"
          value={statusFilter}
          onChange={(ev) => setStatusFilter(ev.target.value)}
        >
          <option value="">All statuses</option>
          <option value="verified">Verified</option>
          <option value="skipped">Skipped</option>
          <option value="copying">Copying</option>
          <option value="failed">Failed</option>
          <option value="paused_disconnected">Disconnected</option>
        </select>
      </div>

      {error ? (
        <div className="inline-banner error" role="alert">
          <IconAlert />
          <div>
            <span>{error}</span>{" "}
            <button type="button" className="btn-link" onClick={() => fetchHistory(0, false)}>
              Retry
            </button>
          </div>
        </div>
      ) : null}

      {loading ? (
        <div className="panel">
          <p className="device-meta">Loading verified backup ledger...</p>
        </div>
      ) : items.length === 0 ? (
        <div className="panel empty-state">
          <IconLedger />
          <h3>No matching backup entries</h3>
          <p>
            {q || camera || destId || statusFilter
              ? "No files match your active filters. Clear filters to view all recorded transfers."
              : "Connect a camera or ingest a local folder from Live Dock to populate the backup ledger."}
          </p>
          {q || camera || destId || statusFilter ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setQ("");
                setCamera("");
                setDestId("");
                setStatusFilter("");
              }}
            >
              Clear Filters
            </button>
          ) : total === 0 ? (
            <button type="button" className="btn btn-primary btn-sm" onClick={onNavigateDock}>
              Open Live Dock
            </button>
          ) : null}
        </div>
      ) : (
        <>
          <div className="table-wrap">
            <table className="ledger-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th>Camera</th>
                  <th>Capture Date</th>
                  <th>Destination</th>
                  <th>Size</th>
                  <th>Status</th>
                  <th>Updated</th>
                  <th>Path</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const isCopied = copiedId === item.id;
                  return (
                    <tr key={item.id} className={isCopied ? "row-copied" : ""}>
                      <td>
                        <div className="mono">{item.file_name}</div>
                        {item.error_message && item.status !== "skipped" ? (
                          <div className="field-hint text-status-error">
                            {item.error_message}
                          </div>
                        ) : null}
                      </td>
                      <td>{cameraDisplayName(item.camera_type)}</td>
                      <td className="mono">{item.capture_date}</td>
                      <td>{item.destination_name}</td>
                      <td className="tabular">{formatBytes(item.file_size)}</td>
                      <td>
                        <span
                          className={`status-tag ${
                            item.status === "verified"
                              ? "success"
                              : item.status === "failed"
                                ? "error"
                                : item.status === "paused_disconnected"
                                  ? "warning"
                                  : ""
                          }`}
                        >
                          {item.status === "verified" ? <IconCheck /> : item.status === "failed" ? <IconAlert /> : null}
                          {statusLabel(item.status)}
                        </span>
                      </td>
                      <td className="tabular">{formatTimestamp(item.updated_at)}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => handleCopyPath(item)}
                        >
                          {isCopied ? <IconCheck /> : <IconCopy />}
                          <span>{isCopied ? "Copied" : "Copy Path"}</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="pagination-bar">
            <span className="field-hint tabular">
              Showing {items.length} of {total} record(s).
            </span>
            {items.length < total ? (
              <button
                type="button"
                className="btn btn-sm"
                disabled={loadingMore}
                onClick={() => fetchHistory(items.length, true)}
              >
                {loadingMore ? "Loading..." : `Load More (${total - items.length} remaining)`}
              </button>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}
