export interface TransferProgressCardProps {
  id: string;
  title: string;
  subtitle: string;
  percent: number;
  metrics: Array<{ label: string; value: string }>;
  onCancel: () => void;
  cancelLabel?: string;
}

export function TransferProgressCard({
  id,
  title,
  subtitle,
  percent,
  metrics,
  onCancel,
  cancelLabel = "Stop Transfer",
}: TransferProgressCardProps) {
  const clamped = Math.max(0, Math.min(100, percent));

  return (
    <section id={id} className="section-block panel transfer-card">
      <div className="device-top">
        <div>
          <h2 className="section-heading heading-tight">{title}</h2>
          <div className="device-meta mono">{subtitle}</div>
        </div>
        <button type="button" className="btn btn-sm btn-danger" onClick={onCancel}>
          {cancelLabel}
        </button>
      </div>
      <div
        className="progress-track"
        role="progressbar"
        aria-valuenow={Math.round(clamped)}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={title}
      >
        <div className="progress-fill" style={{ width: `${clamped}%` }} />
      </div>
      <div className="device-metrics tabular">
        {metrics.map((metric) => (
          <div key={metric.label}>
            <strong>{metric.value}</strong>
            <span>{metric.label}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
