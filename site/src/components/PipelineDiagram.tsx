import { useEffect, useRef } from "react";
import { createTimeline, stagger, svg } from "animejs";

export function PipelineDiagram() {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const tl = createTimeline({ defaults: { ease: "outQuart" } });
    tl.add(svg.createDrawable(el.querySelectorAll(".pipe-line")), {
      draw: "0 1",
      duration: 680,
      delay: stagger(90),
    }).add(
      el.querySelectorAll(".pipe-box"),
      { opacity: [0.4, 1], translateY: [6, 0], duration: 380, delay: stagger(70) },
      "-=480"
    );
    return () => { tl.pause(); };
  }, []);

  return (
    <div ref={ref} className="pipeline-wrap">
      <svg viewBox="0 0 880 144" className="pipeline-svg" role="img" aria-label="CamUP copy-and-keep backup flow using USB detection, SHA-256 SQLite deduplication, rclone fan-out, and untouched camera originals">
        <path className="pipe-line" d="M 152 62 L 210 62" stroke="var(--action-primary)" strokeWidth="2.4" fill="none" />
        <path className="pipe-line" d="M 366 62 L 424 62" stroke="var(--action-primary)" strokeWidth="2.4" fill="none" />
        <path className="pipe-line" d="M 592 62 L 650 62" stroke="var(--status-success)" strokeWidth="2.4" fill="none" />
        <path className="pipe-line" d="M 498 90 L 498 118 L 650 118" stroke="var(--status-warning)" strokeWidth="1.8" strokeDasharray="5 4" fill="none" />

        <g className="pipe-box">
          <rect x="12" y="34" width="140" height="56" rx="8" fill="var(--surface-elevated)" stroke="var(--border-strong)" strokeWidth="1.5" />
          <text x="82" y="58" textAnchor="middle" fill="var(--text-primary)" fontSize="13" fontWeight="600">USB / SD Plug-In</text>
          <text x="82" y="76" textAnchor="middle" fill="var(--text-muted)" fontSize="11">Win32 / /Volumes</text>
        </g>

        <g className="pipe-box">
          <rect x="210" y="34" width="156" height="56" rx="8" fill="var(--surface-elevated)" stroke="var(--border-strong)" strokeWidth="1.5" />
          <text x="288" y="58" textAnchor="middle" fill="var(--text-primary)" fontSize="13" fontWeight="600">SHA-256 Ledger</text>
          <text x="288" y="76" textAnchor="middle" fill="var(--text-muted)" fontSize="11">SQLite WAL dedupe</text>
        </g>

        <g className="pipe-box">
          <rect x="424" y="34" width="168" height="56" rx="8" fill="var(--surface-elevated)" stroke="var(--action-primary)" strokeWidth="1.5" />
          <text x="508" y="58" textAnchor="middle" fill="var(--text-primary)" fontSize="13" fontWeight="600">rclone Fan-Out</text>
          <text x="508" y="76" textAnchor="middle" fill="var(--text-muted)" fontSize="11">SSE live progress</text>
        </g>

        <g className="pipe-box">
          <rect x="650" y="34" width="218" height="56" rx="8" fill="var(--status-success-bg)" stroke="var(--status-success)" strokeWidth="1.5" />
          <text x="759" y="58" textAnchor="middle" fill="var(--status-success)" fontSize="13" fontWeight="600">Verified Multi-Cloud</text>
          <text x="759" y="76" textAnchor="middle" fill="var(--text-secondary)" fontSize="11">Drive, OneDrive, S3, NAS</text>
        </g>

        <g className="pipe-box">
          <rect x="650" y="102" width="218" height="32" rx="6" fill="var(--status-warning-bg)" stroke="var(--status-warning)" strokeWidth="1.2" />
          <text x="759" y="122" textAnchor="middle" fill="var(--status-warning)" fontSize="11.5" fontWeight="600">Originals stay untouched on SD / Cloud</text>
        </g>
      </svg>
    </div>
  );
}
