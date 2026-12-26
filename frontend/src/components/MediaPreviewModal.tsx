import { useEffect, useState } from "react";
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
  const [mediaError, setMediaError] = useState(false);
  const [retryNonce, setRetryNonce] = useState(0);

  useEffect(() => {
    setMediaError(false);
  }, [open, previewUrl]);

  const handleRetry = () => {
    setMediaError(false);
    setRetryNonce((n) => n + 1);
    onRetry?.();
  };

  const displayError = error || (mediaError ? "Could not load preview media." : null);

  return (
    <Modal open={open} title={title} onClose={onClose} wide>
      <div className="preview-modal-body">
        {subtitle ? <div className="device-meta mono meta-spaced">{subtitle}</div> : null}

        <div className="preview-stage">
          {loading ? (
            <div className="preview-placeholder">
              {mediaType === "image" ? <IconImage /> : <IconVideo />}
              <span>{loadingLabel || "Preparing preview..."}</span>
            </div>
          ) : displayError ? (
            <div className="preview-placeholder preview-error">
              <IconAlert />
              <span>{displayError}</span>
              {onRetry || mediaError ? (
                <button type="button" className="btn btn-sm" onClick={handleRetry}>
                  Retry Preview
                </button>
              ) : null}
            </div>
          ) : previewUrl ? (
            effectiveKind === "image" ? (
              <img
                key={`${previewUrl}:${retryNonce}`}
                src={previewUrl}
                alt={title}
                width={960}
                height={540}
                className="preview-media"
                onError={() => setMediaError(true)}
              />
            ) : (
              <video
                key={`${previewUrl}:${retryNonce}`}
                src={previewUrl}
                controls
                playsInline
                preload="metadata"
                width={960}
                height={540}
                className="preview-media"
                onError={() => setMediaError(true)}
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
          <div className="preview-parts">
            <div className="device-meta tabular meta-spaced-sm">
              {parts.length} part(s)
              {totalBytes ? ` | Total ${formatBytes(totalBytes)}` : ""}
            </div>
            <div className="table-wrap">
              <table className="ledger-table table-compact">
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
