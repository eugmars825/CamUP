import type { ToastMessage } from "../types";
import { IconAlert, IconCheck, IconClose } from "./Icons";

interface ToastStackProps {
  toasts: ToastMessage[];
  onDismiss: (id: string) => void;
}

export function ToastStack({ toasts, onDismiss }: ToastStackProps) {
  if (toasts.length === 0) return null;
  return (
    <div className="toast-stack" role="status" aria-live="polite">
      {toasts.map((toast) => (
        <div key={toast.id} className={`toast toast-${toast.level}`}>
          {toast.level === "error" || toast.level === "warning" ? (
            <IconAlert />
          ) : (
            <IconCheck />
          )}
          <div className="toast-body">
            <div className="toast-title">{toast.title}</div>
            {toast.message ? <div className="toast-msg">{toast.message}</div> : null}
          </div>
          {toast.onUndo ? (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              onClick={() => {
                toast.onUndo?.();
                onDismiss(toast.id);
              }}
            >
              {toast.undoLabel || "Undo"}
            </button>
          ) : null}
          <button
            type="button"
            className="icon-btn"
            aria-label="Dismiss notification"
            onClick={() => onDismiss(toast.id)}
          >
            <IconClose />
          </button>
        </div>
      ))}
    </div>
  );
}
