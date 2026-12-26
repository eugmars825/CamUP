import { useEffect, useRef } from "react";
import { createTimeline, stagger } from "animejs";

const STEPS = [
  {
    num: "01",
    title: "USB / SD Plug-In",
    desc: "Watches Win32 drive mounts and macOS /Volumes in real time.",
    tone: "default",
  },
  {
    num: "02",
    title: "SHA-256 Ledger",
    desc: "SQLite WAL hashes each clip to skip duplicates on re-plug.",
    tone: "default",
  },
  {
    num: "03",
    title: "rclone Fan-Out",
    desc: "Streams verified uploads with live SSE progress and speed caps.",
    tone: "accent",
  },
  {
    num: "04",
    title: "Verified Multi-Cloud",
    desc: "Google Drive, OneDrive, R2, S3, and local NAS updated together.",
    tone: "success",
  },
];

export function PipelineDiagram() {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const tl = createTimeline({ defaults: { ease: "outQuart" } });
    tl.add(el.querySelectorAll(".pipe-step"), {
      opacity: [0.55, 1],
      translateY: [6, 0],
      duration: 360,
      delay: stagger(65),
    });
    return () => { tl.pause(); };
  }, []);

  return (
    <div
      ref={ref}
      className="pipeline-flow"
      role="region"
      aria-label="CamUP copy-and-keep backup flow using USB detection, SHA-256 SQLite deduplication, rclone fan-out, and untouched camera originals"
    >
      <div className="pipe-grid">
        {STEPS.map((step) => (
          <div key={step.num} className={`pipe-step pipe-step-${step.tone}`}>
            <span className="pipe-num tabular-nums">{step.num}</span>
            <strong className="pipe-title">{step.title}</strong>
            <span className="pipe-desc">{step.desc}</span>
          </div>
        ))}
      </div>
      <div className="pipe-guard">
        <span className="pipe-guard-dot" aria-hidden="true" />
        <span>Originals stay untouched on SD card and cloud source</span>
      </div>
    </div>
  );
}
