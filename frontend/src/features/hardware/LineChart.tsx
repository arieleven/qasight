import { formatRunTime } from "../../lib/format";

/** One colour per line, in order; distinct on the dark background. */
export const SERIES_COLORS = ["#60a5fa", "#f472b6", "#34d399", "#fbbf24", "#a78bfa", "#22d3ee", "#a3e635", "#e2e8f0"];
/** The line the page warns about (a suspect node) is red, and no other line is. */
const EMPHASIS_COLOR = "#f87171";

function colorOf(series: LineSeries, index: number): string {
  return series.emphasis ? EMPHASIS_COLOR : SERIES_COLORS[index % SERIES_COLORS.length];
}

export interface LinePoint {
  /** Seconds since the epoch. */
  x: number;
  y: number;
  /** Shown on hover after the time. */
  note?: string;
}

export interface LineSeries {
  label: string;
  points: LinePoint[];
  /** Drawn thicker, for the line the page is about (a suspect node). */
  emphasis?: boolean;
}

interface LineChartProps {
  series: LineSeries[];
  /** "%" draws 0-100; anything else fits the data. */
  unit: string;
  label: string;
  format?: (value: number) => string;
}

function defaultFormat(value: number, unit: string): string {
  if (unit === "%") return `${Math.round(value)}%`;
  const text = Math.abs(value) >= 1000 ? Math.round(value).toLocaleString("en-US") : String(Number(value.toPrecision(3)));
  return unit ? `${text} ${unit}` : text;
}

/**
 * Lines over time, one per hardware (or node, site...), sharing one time axis.
 * The lines stretch with the box; the dots are HTML so they stay round, and each has
 * a tooltip. A text alternative lists every value for screen readers.
 */
export function LineChart({ series, unit, label, format }: LineChartProps) {
  const fmt = format ?? ((v: number) => defaultFormat(v, unit));
  const all = series.flatMap((s) => s.points);
  if (all.length === 0) return <p className="text-sm text-ink-400">Nothing to draw yet.</p>;
  const xs = all.map((p) => p.x);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  let minY = unit === "%" ? 0 : Math.min(...all.map((p) => p.y));
  let maxY = unit === "%" ? 100 : Math.max(...all.map((p) => p.y));
  if (unit !== "%") {
    const pad = (maxY - minY) * 0.1 || Math.abs(maxY) * 0.1 || 1;
    minY = Math.max(0, minY - pad);
    maxY += pad;
  }
  const spanX = maxX - minX || 1;
  const spanY = maxY - minY || 1;
  const px = (x: number) => ((x - minX) / spanX) * 100;
  const py = (y: number) => 100 - ((y - minY) / spanY) * 100;
  const alt = `${label}. ${series
    .map((s) => `${s.label}: ${s.points.map((p) => `${formatRunTime(p.x)} ${fmt(p.y)}`).join(", ")}`)
    .join(". ")}`;

  return (
    <div>
      <div className="flex gap-2">
        <div className="flex h-48 w-16 shrink-0 flex-col justify-between pb-5 text-right font-mono text-[11px] text-ink-400" aria-hidden>
          <span>{fmt(maxY)}</span>
          <span>{fmt((maxY + minY) / 2)}</span>
          <span>{fmt(minY)}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="relative h-44 border-b border-l border-white/10" role="img" aria-label={alt}>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full overflow-visible" aria-hidden>
              <line x1="0" y1="50" x2="100" y2="50" className="stroke-white/10" strokeWidth="1" vectorEffect="non-scaling-stroke" />
              {series.map((s, i) =>
                s.points.length > 1 ? (
                  <polyline
                    key={s.label}
                    points={s.points.map((p) => `${px(p.x).toFixed(2)},${py(p.y).toFixed(2)}`).join(" ")}
                    fill="none"
                    stroke={colorOf(s, i)}
                    strokeWidth={s.emphasis ? 3 : 1.75}
                    vectorEffect="non-scaling-stroke"
                    strokeLinejoin="round"
                  />
                ) : null
              )}
            </svg>
            {series.map((s, i) =>
              s.points.map((p, j) => (
                <span
                  key={`${s.label}-${j}`}
                  title={`${s.label} · ${formatRunTime(p.x)} · ${fmt(p.y)}${p.note ? ` · ${p.note}` : ""}`}
                  className="absolute h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border border-ink-950"
                  style={{ left: `${px(p.x)}%`, top: `${py(p.y)}%`, background: colorOf(s, i) }}
                />
              ))
            )}
          </div>
          <div className="mt-1 flex justify-between font-mono text-[10px] text-ink-500" aria-hidden>
            <span>{formatRunTime(minX)}</span>
            <span>{formatRunTime(maxX)}</span>
          </div>
        </div>
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-300" aria-label="Lines">
        {series.map((s, i) => (
          <li key={s.label} className="flex items-center gap-1.5">
            <span className="inline-block h-2 w-4 rounded-full" style={{ background: colorOf(s, i) }} aria-hidden />
            <span className={s.emphasis ? "font-semibold text-white" : ""}>{s.label}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
