import { formatBytes } from "../format";
import type { CloudPart } from "../types";
import { IconAlert, IconImage, IconVideo } from "./Icons";
import { Modal } from "./Modal";

interface MediaPreviewModalProps {
  open: boolean;
  title: string;
  mediaType: "image" | "video";
  subtitle?: string;
  previewUrl: string | null;
  previewKind: "image" | "video" | null;
  loading: boolean;
  loadingLabel?: string;
  error: string | null;
  parts?: CloudPart[];
  totalBytes?: number | null;
  onRetry?: () => void;
  onClose: () => void;
}

export function MediaPreviewModal({
  open,
  title,
  mediaType,
  subtitle,
  previewUrl,
  previewKind,
  loading,
  loadingLabel,
  error,
  parts,
  totalBytes,
  onRetry,
  onClose,
}: MediaPreviewModalProps) {
  const effectiveKind = previewKind || mediaType;

  return (
    <Modal open={open} title={title} onClose={onClose} wide>
      <div className="preview-modal-body">
        {subtitle ? <div className="device-meta mono" style={{ marginBottom: 10 }}>{subtitle}</div> : null}

        <div className="preview-stage">
          {loading ? (
            <div className="preview-placeholder">
              {mediaType === "image" ? <IconImage /> : <IconVideo />}
              <span>{loadingLabel || "Preparing preview..."}</span>
            </div>
          ) : error ? (
            <div className="preview-placeholder preview-error">
              <IconAlert />
              <span>{error}</span>
              {onRetry ? (
                <button type="button" className="btn btn-sm" onClick={onRetry}>
                  Retry Preview
                </button>
              ) : null}
            </div>
          ) : previewUrl ? (
            effectiveKind === "image" ? (
              <img src={previewUrl} alt={title} width={960} height={540} className="preview-media" />
            ) : (
              <video
                src={previewUrl}
                controls
                playsInline
                preload="metadata"
                width={960}
                height={540}
                className="preview-media"
              />
            )
          ) : (
            <div className="preview-placeholder">
              {mediaType === "image" ? <IconImage /> : <IconVideo />}
              <span>No preview generated yet.</span>
            </div>
          )}
        </div>

        {parts && parts.length > 0 ? (
          <div style={{ marginTop: 14 }}>
            <div className="device-meta tabular" style={{ marginBottom: 6 }}>
              {parts.length} part(s)
              {totalBytes ? ` | Total ${formatBytes(totalBytes)}` : ""}
            </div>
            <div className="table-wrap">
              <table className="ledger-table" style={{ minWidth: 0 }}>
                <thead>
                  <tr>
                    <th>File</th>
                    <th>Size</th>
                  </tr>
                </thead>
                <tbody>
                  {parts.map((part) => (
                    <tr key={part.file_name}>
                      <td className="mono">{part.file_name}</td>
                      <td className="tabular">{formatBytes(part.size)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </div>
    </Modal>
  );
}
