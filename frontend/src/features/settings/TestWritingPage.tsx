import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient, type WriteTestsCurve } from "../../lib/api-client";
import { Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { DemoExampleNote, useIsDemoExample } from "../../components/DemoExampleNote";
import { ENGINE_QUERY_KEY, EnginePicker } from "./EnginePicker";
import { SettingsTabs } from "./SettingsTabs";

type Level = WriteTestsCurve["levels"][number];
type Fit = NonNullable<WriteTestsCurve["fit"]>;
type Line = WriteTestsCurve["lines"][number];
type LevelName = "write" | "review" | "bug-hunt" | "raise-bar";
type Best = NonNullable<WriteTestsCurve["best"]>;
/** What the x axis measures: API-price dollars (shows the gap between models) or tokens. */
export type Axis = "cost" | "tokens";
/** What the y axis measures: the overall test score, or only planted bugs caught. */
export type Metric = "overall" | "quality";

/** Overall when every measured level has an overall score; bugs caught otherwise. */
export function defaultMetric(series: Series[]): Metric {
  const levels = series.flatMap((s) => s.levels.filter((l) => l.standard && l.quality !== null && l.quality !== undefined));
  return levels.length > 0 && levels.every((l) => l.overall !== null && l.overall !== undefined) ? "overall" : "quality";
}

/**
 * The series as the chart draws them for *metric*: on the overall score each level and run
 * point shows its overall score, and the existing-tests point and the fitted curve (both
 * bugs caught only) are left out.
 */
export function onMetric(series: Series[], metric: Metric): Series[] {
  if (metric === "quality") return series;
  return series.map((s) => ({
    ...s,
    baseline: null,
    fit: null,
    levels: s.levels.map((l) => ({ ...l, quality: l.overall ?? null })),
    lines: s.lines.map((line) => ({
      ...line,
      points: line.points
        .filter((p) => p.overall !== null && p.overall !== undefined)
        .map((p) => ({ ...p, quality: p.overall as number }))
    }))
  }));
}

/** One model's curve (or every run's, when only one model was used). */
export type Series = {
  model: string;
  baseline: number | null;
  levels: Level[];
  fit: Fit | null;
  lines: Line[];
  color: number;
};

// Full class names, so Tailwind keeps them. The first is the brand colour.
const STROKES = ["stroke-brand-400", "stroke-sky-400", "stroke-amber-400", "stroke-fuchsia-400", "stroke-emerald-300"];
const FILLS = ["fill-brand-500", "fill-sky-400", "fill-amber-400", "fill-fuchsia-400", "fill-emerald-300"];
const DOTS = ["bg-brand-500", "bg-sky-400", "bg-amber-400", "bg-fuchsia-400", "bg-emerald-300"];
const color = (index: number) => index % STROKES.length;

/** Every model's series from the curve response; one series for all runs when there's one model. */
export function seriesOf(data: WriteTestsCurve): Series[] {
  const models = data.models ?? [];
  if (models.length <= 1) {
    return [
      {
        model: models[0]?.model ?? "all",
        baseline: data.baseline ?? null,
        levels: data.levels,
        fit: data.fit ?? null,
        lines: data.lines,
        color: 0
      }
    ];
  }
  return models.map((m, index) => ({
    model: m.model,
    baseline: m.baseline ?? null,
    levels: m.levels,
    fit: m.fit ?? null,
    lines: data.lines.filter((line) => (line.model ?? "default") === m.model),
    color: color(index)
  }));
}

const WIDE = 640;
const NARROW = 360;
const H = 300;

/** Narrow chart on a phone, so its labels stay readable instead of shrinking with the page. */
function useChartWidth(): number {
  const query = "(max-width: 640px)";
  const [narrow, setNarrow] = useState(() => typeof window !== "undefined" && window.matchMedia?.(query).matches);
  useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return;
    const update = () => setNarrow(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return narrow ? NARROW : WIDE;
}
const PAD = { top: 18, right: 22, bottom: 40, left: 44 };

export function formatCost(usd: number): string {
  if (usd <= 0) return "$0";
  if (usd < 0.01) return `$${Number(usd.toPrecision(1))}`;
  if (usd < 10) return `$${usd.toFixed(2)}`;
  return `$${Math.round(usd)}`;
}

/** The x value of a level or run point on *axis* (null when a cost wasn't reported). */
export function xValue(point: { tokens: number; cost_usd?: number | null }, axis: Axis): number | null {
  if (axis === "tokens") return point.tokens;
  return point.cost_usd !== null && point.cost_usd !== undefined && point.cost_usd > 0 ? point.cost_usd : null;
}

/** Cost when every measured level of every series has one; tokens otherwise. */
export function defaultAxis(series: Series[]): Axis {
  const levels = series.flatMap((s) => s.levels.filter((l) => l.standard && l.quality !== null && l.quality !== undefined));
  return levels.length > 0 && levels.every((l) => xValue(l, "cost") !== null) ? "cost" : "tokens";
}

export function formatTokens(tokens: number): string {
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M`;
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}k`;
  return String(tokens);
}

/** quality = 100 - (100 - baseline) * (1 + tokens / scale) ^ -power: close to 100, never there. */
export function fitted(fit: Fit, tokens: number): number {
  return 100 - (100 - fit.baseline) * Math.pow(1 + tokens / fit.scale, -fit.power);
}

function niceMax(value: number): number {
  if (value <= 0) return 10_000;
  const exp = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) {
    if (step * exp >= value) return step * exp;
  }
  return 10 * exp;
}

/** Evenly spaced ticks whose step is a round number (30k, not 37.5k). */
export function tokenTicks(max: number, counts: number[]): number[] {
  const round = (step: number) => step % (step >= 10_000 ? 5_000 : 500) === 0;
  const n = counts.find((c) => round(max / c)) ?? counts[counts.length - 1];
  return Array.from({ length: n + 1 }, (_, i) => (i * max) / n);
}

function isLevelName(name: string): name is LevelName {
  return name === "write" || name === "review" || name === "bug-hunt" || name === "raise-bar";
}

type View = { yMin: number; yTicks: number[]; logX: boolean; tMin: number };

/**
 * The zoomed axes: quality from a round number just under the lowest level point to 100,
 * tokens on a log scale from a round number under the cheapest point. With no points
 * (or zoom off) it is the full 0 to 100, 0 to max view.
 */
export function zoomedView(qualities: number[], tokens: number[], maxTokens: number): View {
  if (!qualities.length) return { yMin: 0, yTicks: [0, 25, 50, 75, 100], logX: false, tMin: 0 };
  const low = Math.min(...qualities);
  const gap = Math.max(100 - low, 4);
  const raw = Math.max(0, low - gap * 0.6);
  const step = [1, 2, 5, 10, 25].find((s) => (100 - Math.floor(raw / s) * s) / s <= 6) ?? 25;
  const yMin = Math.max(0, Math.floor(raw / step) * step);
  const yTicks: number[] = [];
  for (let t = yMin; t <= 100 + 1e-9; t += step) yTicks.push(Math.round(t * 10) / 10);
  // Tokens are whole numbers, but a cost axis goes down to fractions of a cent.
  const positive = tokens.filter((t) => t > 0);
  const cheapest = positive.length ? Math.min(...positive) : 1;
  // The largest 1-2-5 step under the cheapest point, so the axis has no empty decade.
  const under = cheapest * 0.7;
  const decade = 10 ** Math.floor(Math.log10(under));
  const tMin = [5, 2, 1].map((m) => m * decade).find((t) => t <= under) ?? decade;
  const logX = Number.isFinite(cheapest) && maxTokens / tMin > 3;
  return { yMin, yTicks, logX, tMin };
}

/** 1-2-5 ticks between *min* and *max* on a log scale, at most about *count* of them. */
export function logTicks(min: number, max: number, count: number): number[] {
  const all: { t: number; m: number }[] = [];
  for (let e = Math.floor(Math.log10(min)); 10 ** e <= max; e++) {
    for (const m of [1, 2, 5]) {
      const t = Number((m * 10 ** e).toPrecision(6));
      if (t >= min && t <= max) all.push({ t, m });
    }
  }
  if (all.length <= count) return all.map((a) => a.t);
  return all.filter((a) => a.m === 1).map((a) => a.t);
}

/**
 * Tokens on x, quality on y. Each recorded run is a faint line; each level is a
 * point at its median, and the fitted curve shows the gains getting smaller as it
 * nears the dashed 100 line. With several models each has its own curve in its own
 * colour; the active one is drawn on top with its runs. Points are buttons: picking
 * one picks that model and level, shows what the level runs and lets an admin make
 * the pair the default.
 */
function CurveChart({
  series,
  active,
  picked,
  onPick,
  zoom,
  axis,
  best,
  metric
}: {
  series: Series[];
  active: string;
  picked: string;
  onPick: (model: string, level: string) => void;
  zoom: boolean;
  axis: Axis;
  best: Best | null;
  metric: Metric;
}) {
  const W = useChartWidth();
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const multi = series.length > 1;
  const main = series.find((s) => s.model === active) ?? series[0];
  const fmt = axis === "cost" ? formatCost : formatTokens;
  const unit = axis === "cost" ? "" : " tokens";
  const xs = (values: (number | null)[]) => values.filter((v): v is number => v !== null);
  const maxTokens = niceMax(
    Math.max(
      ...xs(series.flatMap((s) => s.levels.map((l) => xValue(l, axis)))),
      ...xs(main.lines.flatMap((line) => line.points.map((p) => xValue(p, axis)))),
      axis === "cost" ? 0.01 : 1
    ) * 1.08
  );
  // On the cost axis a level without a reported cost can't be placed, so it is left out.
  const measuredOf = (s: Series) =>
    s.levels.filter((l) => l.quality !== null && l.quality !== undefined && xValue(l, axis) !== null);
  const at = (l: { tokens: number; cost_usd?: number | null }) => xValue(l, axis) as number;
  const levelPoints = series.flatMap((s) => measuredOf(s).filter((l) => l.standard));
  // Zoomed: quality from just under the lowest level to 100, tokens on a log scale, so the
  // differences between levels and models fill the chart. The existing-tests point (0 tokens,
  // usually far below) becomes a marker at the bottom-left corner.
  const view = zoomedView(
    zoom ? levelPoints.map((l) => l.quality as number) : [],
    zoom ? levelPoints.map(at) : [],
    maxTokens
  );
  const x = (t: number) =>
    view.logX
      ? PAD.left + (Math.log(Math.max(t, view.tMin) / view.tMin) / Math.log(maxTokens / view.tMin)) * innerW
      : PAD.left + (t / maxTokens) * innerW;
  const y = (q: number) =>
    PAD.top + innerH - ((Math.max(view.yMin, Math.min(100, q)) - view.yMin) / (100 - view.yMin)) * innerH;
  const curves = useMemo(
    () =>
      series.map((s) => {
        if (!s.fit) return null;
        const steps = 60;
        return Array.from({ length: steps + 1 }, (_, i) => {
          const t = view.logX
            ? view.tMin * Math.pow(maxTokens / view.tMin, i / steps)
            : (i / steps) * maxTokens;
          return `${i === 0 ? "M" : "L"}${x(t).toFixed(1)},${y(fitted(s.fit as Fit, t)).toFixed(1)}`;
        }).join(" ");
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [series, maxTokens, W, view.logX, view.tMin, view.yMin]
  );
  const xTicks = view.logX
    ? logTicks(view.tMin, maxTokens, W === NARROW ? 4 : 7)
    : axis === "cost"
      ? Array.from({ length: 5 }, (_, i) => (i * maxTokens) / 4)
      : tokenTicks(maxTokens, W === NARROW ? [3, 2] : [5, 4, 6, 3, 2]);
  const yTicks = view.yTicks;
  const baselineHidden = main.baseline !== null && (view.logX || main.baseline < view.yMin);
  const describe = series
    .map(
      (s) =>
        (multi ? `${s.model}: ` : "") +
        measuredOf(s)
          .filter((l) => l.standard)
          .map((l) => `${l.name} ${l.quality} at ${fmt(at(l))}${unit}`)
          .join(", ")
    )
    .join("; ");
  const order = [...series.filter((s) => s.model !== main.model), main];
  // Level labels sit above and to the left of their points (the curves rise to the right, so
  // that corner is free); near the left edge they go below and to the right. A label that
  // would overlap one already placed moves a row further out until it is clear.
  const labels = new Map<string, { x: number; y: number; anchor: "start" | "end" }>();
  const placed: { x0: number; x1: number; y: number }[] = [];
  const labelW = W === NARROW ? 80 : 110;
  for (const level of measuredOf(main)
    .filter((l) => l.standard)
    .sort((a, b) => at(a) - at(b))) {
    const px = x(at(level));
    const py = y(level.quality as number);
    const left = px - 12 - labelW > PAD.left;
    const lx = left ? px - 12 : px + 10;
    let ly = left ? py - 12 : py + 26;
    const x0 = left ? lx - labelW : lx;
    const clash = () => placed.some((p) => p.x0 < x0 + labelW && x0 < p.x1 && Math.abs(p.y - ly) < 17);
    while (clash()) ly += left ? -18 : 18;
    placed.push({ x0, x1: x0 + labelW, y: ly });
    labels.set(level.name, { x: lx, y: ly, anchor: left ? "end" : "start" });
  }

  return (
    <svg
      data-chart
      viewBox={`0 0 ${W} ${H}`}
      width="100%"
      role="group"
      aria-label={`Quality against ${axis === "cost" ? "cost" : "tokens"}. ${main.baseline !== null ? `Existing tests ${main.baseline}. ` : ""}${describe}`}
      className="select-none overflow-visible"
    >
      {yTicks.map((t) => (
        <g key={`y${t}`}>
          <line
            x1={PAD.left}
            x2={W - PAD.right}
            y1={y(t)}
            y2={y(t)}
            className={t === 100 ? "stroke-brand-300/70" : "stroke-white/10"}
            strokeDasharray={t === 100 ? "6 5" : undefined}
            strokeWidth={1}
          />
          <text x={PAD.left - 8} y={y(t)} className="fill-ink-400" fontSize={12} textAnchor="end" dominantBaseline="middle">
            {t}
          </text>
        </g>
      ))}
      {/* Top left: the points that reach 100 gather on the right. */}
      <text x={PAD.left + 6} y={y(100) - 7} className="fill-brand-300" fontSize={11} textAnchor="start">
        {metric === "overall"
          ? W === NARROW
            ? "100: perfect on every part"
            : "100: perfect on every part of the score"
          : W === NARROW
            ? "100: every bug caught"
            : "100: every planted bug caught"}
      </text>
      {xTicks.map((t) => (
        <text key={`x${t}`} x={x(t)} y={H - PAD.bottom + 18} className="fill-ink-400" fontSize={12} textAnchor="middle">
          {axis === "cost" ? formatCost(t) : formatTokens(Math.round(t))}
        </text>
      ))}
      <text x={PAD.left + innerW / 2} y={H - 4} className="fill-ink-300" fontSize={12} textAnchor="middle">
        {axis === "cost" ? "cost per file (API prices)" : "tokens per file"}
      </text>
      <text x={12} y={PAD.top + innerH / 2} className="fill-ink-300" fontSize={12} textAnchor="middle" transform={`rotate(-90 12 ${PAD.top + innerH / 2})`}>
        {metric === "overall" ? "overall score" : "bugs caught"}
      </text>

      {main.lines.map((line, index) =>
        line.points.length > 1 ? (
          <polyline
            key={line.id ?? index}
            points={line.points
              .filter((p) => (view.logX ? p.tokens > 0 && xValue(p, axis) !== null : p.tokens === 0 || xValue(p, axis) !== null))
              .map((p) => `${x(p.tokens === 0 ? 0 : at(p)).toFixed(1)},${y(p.quality).toFixed(1)}`)
              .join(" ")}
            fill="none"
            className="stroke-white/15"
            pointerEvents="none"
            strokeWidth={1.25}
            strokeLinejoin="round"
          />
        ) : null
      )}
      {/* One model: its fitted curve. Several: each model's measured line, full strength in
          its own colour (named by the chips above), the active one thicker. */}
      {order.map((s) => {
        const isMain = s.model === main.model;
        const pts = [
          ...(s.baseline !== null && !view.logX ? [{ tokens: 0, quality: s.baseline }] : []),
          ...measuredOf(s)
            .filter((l) => l.standard)
            .map((l) => ({ tokens: at(l), quality: l.quality as number }))
        ];
        // The fit is in tokens, so it is drawn only on the tokens axis.
        const path = multi || axis === "cost" ? null : curves[series.indexOf(s)];
        return (
          <g key={`line-${s.model}`} pointerEvents="none">
            {path ? (
              <path
                d={path}
                fill="none"
                className={STROKES[s.color]}
                strokeWidth={2.5}
                strokeLinecap="round"
              />
            ) : null}
            {(multi || axis === "cost") && pts.length > 1 ? (
              <polyline
                points={pts.map((p) => `${x(p.tokens).toFixed(1)},${y(p.quality).toFixed(1)}`).join(" ")}
                fill="none"
                className={STROKES[s.color]}
                strokeWidth={isMain ? 3 : 2}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            ) : null}
          </g>
        );
      })}

      {main.baseline !== null && !baselineHidden ? (
        <g pointerEvents="none">
          <circle cx={x(0)} cy={y(main.baseline)} r={5} className="fill-ink-300" />
          <text x={x(0) + 9} y={y(main.baseline) + 16} className="fill-ink-300" fontSize={12}>
            existing tests {main.baseline}
          </text>
        </g>
      ) : null}
      {main.baseline !== null && baselineHidden ? (
        <text x={PAD.left + 6} y={PAD.top + innerH - 8} className="fill-ink-300" fontSize={12} pointerEvents="none">
          existing tests: {main.baseline} (below the zoomed range)
        </text>
      ) : null}

      {order.map((s) => {
        const isMain = s.model === main.model;
        return measuredOf(s).map((level) => {
          const cx = x(at(level));
          const cy = y(level.quality as number);
          const isBest = multi && best?.cheapest.model === s.model && best.cheapest.level === level.name;
          if (!level.standard) {
            return isMain ? (
              <g key={`o-${s.model}-${level.name}`} pointerEvents="none">
                <circle cx={cx} cy={cy} r={4} className="fill-ink-400" />
                <text x={cx + 7} y={cy + 4} className="fill-ink-400" fontSize={11}>
                  {level.name}
                </text>
              </g>
            ) : null;
          }
          const activePoint = isMain && level.name === picked;
          const name = multi ? `${s.model} ${level.name}` : level.name;
          return (
            <g
              key={`${s.model}-${level.name}`}
              role="button"
              tabIndex={0}
              aria-pressed={activePoint}
              aria-label={`${name}: ${metric === "overall" ? "overall" : "quality"} ${level.quality} at ${fmt(at(level))}${unit}, ${level.runs} run${level.runs === 1 ? "" : "s"}${isBest ? ", best value" : ""}`}
              className="cursor-pointer [&:focus-visible>circle:first-child]:stroke-white"
              style={{ outline: "none" }}
              onClick={() => onPick(s.model, level.name)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onPick(s.model, level.name);
                }
              }}
            >
              <circle cx={cx} cy={cy} r={14} className="fill-transparent stroke-transparent" strokeWidth={2} />
              <circle
                cx={cx}
                cy={cy}
                r={activePoint ? 9 : isMain ? 7 : 6}
                className={`${activePoint && !multi ? "fill-brand-300" : FILLS[s.color]} stroke-ink-950`}
                strokeWidth={2}
              />
              {activePoint ? <circle cx={cx} cy={cy} r={14} fill="none" className="stroke-brand-300/60" strokeWidth={2} /> : null}
              {isBest ? (
                <g pointerEvents="none">
                  <circle cx={cx} cy={cy} r={17} fill="none" className="stroke-amber-300" strokeWidth={2} strokeDasharray="4 3" />
                  <text
                    x={cy - 24 < PAD.top + 24 ? cx - 24 : cx}
                    y={cy - 24 < PAD.top + 24 ? cy + 4 : cy - 24}
                    textAnchor={cy - 24 < PAD.top + 24 ? "end" : "middle"}
                    className="fill-amber-300"
                    fontSize={12}
                    fontWeight={700}
                  >
                    best value
                  </text>
                </g>
              ) : null}
              {/* Below the point: the curve rises to the right, so the space under it is free. */}
              {isMain ? (
                <text
                  x={labels.get(level.name)?.x ?? cx + 10}
                  y={labels.get(level.name)?.y ?? cy + 26}
                  textAnchor={labels.get(level.name)?.anchor ?? "start"}
                  className={activePoint ? "fill-white" : "fill-ink-200"}
                  fontSize={13}
                  fontWeight={600}
                >
                  {level.name} {level.quality}
                </text>
              ) : null}
            </g>
          );
        });
      })}
    </svg>
  );
}

/** One sentence on the cheapest way to the top score, against the dearest one there. */
function BestValueNote({ best, onPick }: { best: Best; onPick: (model: string, level: string) => void }) {
  const price = (p: Best["cheapest"]) =>
    best.by === "cost" && p.cost_usd ? formatCost(p.cost_usd) : `${formatTokens(p.tokens)} tokens`;
  const overall = best.metric === "overall";
  const score = (p: Best["cheapest"]) => (overall ? p.overall ?? p.quality : p.quality);
  const cheap = best.cheapest;
  const dear = best.dearest;
  const alt = best.cheaper;
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300/40 bg-amber-300/10 px-3 py-2 text-sm">
      <p className="min-w-0 text-ink-100">
        <span className="font-semibold text-amber-200">Best value:</span>{" "}
        <strong className="text-white">
          {cheap.model} {cheap.level}
        </strong>{" "}
        reaches {overall ? "an overall score of " : ""}
        {score(cheap)} for <strong className="text-white">{price(cheap)}</strong>
        {dear ? (
          <>
            . {dear.model} {dear.level} gets {score(dear)} for {price(dear)}
            {best.times ? (
              <>
                , <strong className="text-amber-200">{best.times}× {best.by === "cost" ? "the price" : "the tokens"}</strong>
              </>
            ) : null}
          </>
        ) : null}
        .
        {alt ? (
          <>
            {" "}
            For half the price or less: {alt.model} {alt.level}, {score(alt)} for {price(alt)}.
          </>
        ) : null}
      </p>
      <button
        type="button"
        onClick={() => onPick(cheap.model, cheap.level)}
        className="shrink-0 rounded-full border border-amber-300/50 px-3 py-1 text-xs font-semibold text-amber-200 hover:bg-amber-300/10"
      >
        Pick it
      </button>
    </div>
  );
}

/** The parts of the overall score at the picked model and level, as bars with their weights. */
function ScoreParts({
  parts,
  components,
  overall,
  title
}: {
  parts: { id: string; title: string; weight: number }[];
  components: Record<string, number> | null | undefined;
  overall: number | null | undefined;
  title: string;
}) {
  if (!components) return null;
  return (
    <Card title={title}>
      <p className="mb-3 text-sm text-ink-300">
        Overall <strong className="text-white">{overall ?? "-"}</strong>: the weighted mean of the parts that were
        measured. Parts that need the code&apos;s fixed version (cementing a real bug, real doubts) show only when it was
        given with <code>--fixed</code>.
      </p>
      <ul className="grid gap-2">
        {parts.map((part) => {
          const value = components[part.id];
          const measured = value !== null && value !== undefined;
          return (
            <li key={part.id} className="grid grid-cols-[minmax(0,15rem)_1fr_3rem] items-center gap-3 text-sm">
              <span className="truncate text-ink-200">
                {part.title} <span className="text-xs text-ink-500">×{part.weight}</span>
              </span>
              <span className="h-2 overflow-hidden rounded-full bg-white/10" aria-hidden>
                {measured ? <span className="block h-full rounded-full bg-brand-400" style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /> : null}
              </span>
              <span className={`text-right tabular-nums ${measured ? "text-white" : "text-ink-500"}`}>
                {measured ? value : "n/a"}
              </span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function gainPer10k(level: Level, previous: { tokens: number; quality: number } | null): string {
  if (!previous || level.quality === null || level.quality === undefined) return "";
  const dt = level.tokens - previous.tokens;
  if (dt <= 0) return "";
  const gain = ((level.quality - previous.quality) / dt) * 10_000;
  return `${gain >= 0 ? "+" : ""}${gain.toFixed(1)}`;
}

export function TestWritingPage() {
  const queryClient = useQueryClient();
  const isExample = useIsDemoExample("test-writing");
  const [target, setTarget] = useState<string>("");
  const [picked, setPicked] = useState<string | null>(null);
  const [pickedModel, setPickedModel] = useState<string | null>(null);
  const [zoom, setZoom] = useState(true);
  const [pickedAxis, setPickedAxis] = useState<Axis | null>(null);
  const [pickedMetric, setPickedMetric] = useState<Metric | null>(null);
  const query = useQuery({
    queryKey: ["test-writing-curve", target],
    queryFn: () => apiClient.getWriteTestsCurve(target || undefined)
  });
  const save = useMutation({
    mutationFn: ({ level, model }: { level: LevelName; model?: string }) =>
      apiClient.setWriteTestsLevel(level, target || undefined, model),
    onSuccess: (data) => queryClient.setQueryData(["test-writing-curve", target], data)
  });
  const engines = useQuery({ queryKey: ENGINE_QUERY_KEY, queryFn: () => apiClient.getWriteTestsEngines() });
  const defaultEngine = Array.isArray(engines.data?.engines) ? engines.data?.selected : undefined;
  const data = query.data;
  const allSeries = useMemo(() => (data ? seriesOf(data) : []), [data]);
  const canOverall = defaultMetric(allSeries) === "overall";
  const metric: Metric = pickedMetric ?? defaultMetric(allSeries);
  const series = useMemo(() => onMetric(allSeries, metric), [allSeries, metric]);
  const multi = series.length > 1;
  const axis: Axis = pickedAxis ?? defaultAxis(series);
  const canCost = defaultAxis(series) === "cost";
  const best = data?.best ?? null;
  const savedModel = data?.selected_model ?? null;
  const activeModel =
    pickedModel ??
    (savedModel && series.some((s) => s.model === savedModel) ? savedModel : series[0]?.model ?? "all");
  const active = series.find((s) => s.model === activeModel) ?? series[0];
  const current = picked ?? data?.selected ?? "review";
  const definition = data?.level_definitions.find((l) => l.name === current);
  const stepTitles = new Map((data?.step_definitions ?? []).map((s) => [s.id, s]));
  const measured = active?.levels.find((l) => l.name === current);
  const modelFlag = multi && activeModel !== "default" ? ` --model ${activeModel}` : "";
  const command = `qasight write-tests src/your_module.py --quality ${isLevelName(current) ? current : "review"}${modelFlag}`;
  const pairIsDefault = current === data?.selected && (!multi || activeModel === (savedModel ?? "default"));
  const pairName = multi ? `${activeModel} ${current}` : current;

  const rows: { level: Level; gain: string }[] = [];
  let previous: { tokens: number; quality: number } | null =
    active && active.baseline !== null ? { tokens: 0, quality: active.baseline } : null;
  for (const level of active?.levels.filter((l) => l.standard) ?? []) {
    rows.push({ level, gain: gainPer10k(level, previous) });
    if (level.quality !== null && level.quality !== undefined) previous = { tokens: level.tokens, quality: level.quality };
  }

  return (
    <div>
      <PageHeader
        title="Settings"
        subtitle="Test writing: which engine qasight write-tests runs, how much effort it spends on a file, and the quality it buys."
        documentTitle="Test writing"
      />
      <SettingsTabs />

      {query.isLoading ? (
        <Spinner />
      ) : query.isError || !data ? (
        <EmptyState title="Couldn't load the test-writing curve" message={String(query.error ?? "")} />
      ) : (
        <div className="grid grid-cols-1 gap-6 [&>*]:min-w-0">
          {isExample ? (
            <DemoExampleNote what="The demo has no model, so these runs are made up. Run qasight write-tests on your own code to fill the curve with real ones." />
          ) : null}
          <EnginePicker />
          <Card
            title={axis === "cost" ? "Quality against cost" : "Tokens against quality"}
            actions={
              data.targets.length > 1 ? (
                <label className="flex items-center gap-2 text-xs text-ink-300">
                  <span className="sr-only sm:not-sr-only">File</span>
                  <select
                    value={target}
                    onChange={(event) => setTarget(event.target.value)}
                    className="max-w-[12rem] rounded-lg border border-ink-600 bg-ink-950/80 px-2 py-1 text-xs text-ink-100"
                  >
                    <option value="">All files</option>
                    {data.targets.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </label>
              ) : undefined
            }
          >
            {data.runs === 0 ? (
              <div className="grid gap-2 text-sm text-ink-300">
                <p>No test-writing runs yet. One bug-hunt run gives the whole curve for that file:</p>
                <code className="block overflow-x-auto rounded-lg bg-ink-950/80 px-3 py-2 text-xs text-brand-300">
                  qasight write-tests src/your_module.py --quality bug-hunt
                </code>
                <p className="text-xs">It uses your Claude Code login (no API key) or the model set on the AI tab.</p>
              </div>
            ) : (
              <>
                <p className="mb-3 text-sm text-ink-300">
                  {metric === "overall"
                    ? "The overall score adds up bugs caught on both bars, bugs of kinds it never saw, surviving a refactor, fast and independent tests, clean test code and more (see below), so it keeps ranking models after bugs caught reaches 100."
                    : "Bugs caught is the share of planted bugs the tests catch. Each step costs more tokens and adds less, so the curve flattens toward 100."}{" "}
                  Pick a point to see what it runs.
                </p>
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                {multi ? (
                  <div role="radiogroup" aria-label="Model" className="flex flex-wrap gap-2">
                    {series.map((s) => (
                      <button
                        key={s.model}
                        type="button"
                        role="radio"
                        aria-checked={s.model === activeModel}
                        onClick={() => setPickedModel(s.model)}
                        className={[
                          "flex items-center gap-2 rounded-full border px-3 py-1 text-sm font-semibold transition-colors",
                          s.model === activeModel
                            ? "border-white/40 bg-white/10 text-white"
                            : "border-white/15 text-ink-300 hover:text-white"
                        ].join(" ")}
                      >
                        <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${DOTS[s.color]}`} />
                        {s.model}
                        {s.model === savedModel ? <span className="text-xs font-normal text-brand-300">default</span> : null}
                      </button>
                    ))}
                  </div>
                ) : (
                  <span />
                )}
                <div className="flex flex-wrap gap-2">
                  {canOverall ? (
                    <div role="radiogroup" aria-label="Score" className="flex rounded-full border border-white/15 p-0.5 text-xs font-semibold">
                      {(["overall", "quality"] as const).map((m) => (
                        <button
                          key={m}
                          type="button"
                          role="radio"
                          aria-checked={metric === m}
                          onClick={() => setPickedMetric(m)}
                          className={[
                            "rounded-full px-3 py-0.5",
                            metric === m ? "bg-white/15 text-white" : "text-ink-300 hover:text-white"
                          ].join(" ")}
                        >
                          {m === "overall" ? "Overall score" : "Bugs caught"}
                        </button>
                      ))}
                    </div>
                  ) : null}
                  {canCost ? (
                    <div role="radiogroup" aria-label="X axis" className="flex rounded-full border border-white/15 p-0.5 text-xs font-semibold">
                      {(["cost", "tokens"] as const).map((a) => (
                        <button
                          key={a}
                          type="button"
                          role="radio"
                          aria-checked={axis === a}
                          onClick={() => setPickedAxis(a)}
                          className={[
                            "rounded-full px-3 py-0.5",
                            axis === a ? "bg-white/15 text-white" : "text-ink-300 hover:text-white"
                          ].join(" ")}
                        >
                          {a === "cost" ? "Cost" : "Tokens"}
                        </button>
                      ))}
                    </div>
                  ) : null}
                  <button
                    type="button"
                    aria-pressed={zoom}
                    onClick={() => setZoom((z) => !z)}
                    className="rounded-full border border-white/15 px-3 py-1 text-xs font-semibold text-ink-300 hover:text-white"
                  >
                    {zoom ? "Show from 0" : "Zoom on the differences"}
                  </button>
                </div>
                </div>
                {multi && best && (best.metric ?? "quality") === metric ? (
                  <BestValueNote
                    best={best}
                    onPick={(model, level) => {
                      setPickedModel(model);
                      setPicked(level);
                    }}
                  />
                ) : null}
                <CurveChart
                  series={series}
                  active={activeModel}
                  picked={current}
                  onPick={(model, level) => {
                    setPickedModel(model);
                    setPicked(level);
                  }}
                  zoom={zoom}
                  axis={axis}
                  best={best?.metric === metric || (!best?.metric && metric === "quality") ? best : null}
                  metric={metric}
                />
                <p className="mt-2 text-xs text-ink-400">
                  {data.runs} run{data.runs === 1 ? "" : "s"}
                  {data.target ? ` on ${data.target}` : ""}
                  {multi ? ` with ${series.length} models, one curve each` : ""}. Points are medians; faint lines are single
                  runs{multi ? ` of ${activeModel}` : ""}.{zoom ? ` Zoomed: ${axis === "cost" ? "cost" : "tokens"} on a log scale, quality from just under the lowest level.` : ""}
                  {axis === "cost" ? " Cost is what the same tokens would cost at API prices; on a Claude plan it is a share of your usage limit." : ""}
                </p>
              </>
            )}
          </Card>

          <Card
            title={definition ? `${multi ? `${activeModel}, ` : ""}${definition.title}: ${definition.when}` : "Level"}
            copy={false}
          >
            <div className="grid gap-4 md:grid-cols-[1fr_auto] md:items-start">
              <div className="grid gap-3">
                <div role="radiogroup" aria-label="Quality level" className="flex flex-wrap gap-2">
                  {(data.level_definitions ?? []).map((level) => (
                    <button
                      key={level.name}
                      type="button"
                      role="radio"
                      aria-checked={level.name === current}
                      onClick={() => setPicked(level.name)}
                      className={[
                        "rounded-full border px-3 py-1 text-sm font-semibold transition-colors",
                        level.name === current
                          ? "border-brand-400 bg-brand-500/20 text-white"
                          : "border-white/15 text-ink-300 hover:text-white"
                      ].join(" ")}
                    >
                      {level.title}
                      {level.name === data.selected ? <span className="ml-1 text-xs font-normal text-brand-300">default</span> : null}
                    </button>
                  ))}
                </div>
                {defaultEngine && defaultEngine !== "qasight" ? (
                  <p className="text-xs text-ink-400">
                    Levels are steps of the QASight pipeline engine. Your default engine is {defaultEngine}, so a plain run
                    doesn't use them; <code>--quality</code> (as below) runs the pipeline.
                  </p>
                ) : null}
                {measured ? (
                  <p className="text-sm text-ink-200">
                    Median {metric === "overall" ? "overall score" : "bugs caught"} <strong className="text-white">{measured.quality}</strong> for{" "}
                    <strong className="text-white">{formatTokens(measured.tokens)}</strong> tokens over {measured.runs} run
                    {measured.runs === 1 ? "" : "s"}
                    {measured.cost_usd ? `, about $${measured.cost_usd.toFixed(2)} at API prices` : ""}.
                  </p>
                ) : (
                  <p className="text-sm text-ink-400">Not measured yet on this project.</p>
                )}
                <ol className="grid gap-1.5 text-sm">
                  {(definition?.steps ?? []).map((id, index) => {
                    const step = stepTitles.get(id);
                    return (
                      <li key={id} className="flex gap-2">
                        <span className="w-5 shrink-0 text-right text-xs leading-5 text-ink-500">{index + 1}</span>
                        <span>
                          <span className="font-semibold text-ink-100">{step?.title ?? id}</span>
                          <span className="text-ink-400"> {step?.what}</span>
                        </span>
                      </li>
                    );
                  })}
                </ol>
                <code className="block overflow-x-auto rounded-lg bg-ink-950/80 px-3 py-2 text-xs text-brand-300">{command}</code>
              </div>
              <div className="grid gap-2 md:w-56">
                <button
                  type="button"
                  disabled={!isLevelName(current) || pairIsDefault || save.isPending}
                  onClick={() =>
                    isLevelName(current) && save.mutate({ level: current, model: multi ? activeModel : undefined })
                  }
                  className="rounded-xl bg-brand-500 px-4 py-2 text-sm font-semibold text-ink-950 transition-colors hover:bg-brand-400 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {pairIsDefault ? "This is the default" : save.isPending ? "Saving…" : `Make ${pairName} the default`}
                </button>
                <p className="text-xs text-ink-400">
                  Used by <code>qasight write-tests</code> when no <code>--quality</code>
                  {multi ? (
                    <>
                      {" "}
                      or <code>--model</code>
                    </>
                  ) : null}{" "}
                  is given. Now: {data.selected}
                  {multi ? ` with ${savedModel ?? "the provider's own model"}` : ""} ({data.selected_from}).
                </p>
                {save.isError ? <p className="text-xs text-red-300">{String(save.error)}</p> : null}
              </div>
            </div>
          </Card>

          <ScoreParts
            parts={data.score_parts ?? []}
            components={allSeries.find((x) => x.model === activeModel)?.levels.find((l) => l.name === current)?.components}
            overall={allSeries.find((x) => x.model === activeModel)?.levels.find((l) => l.name === current)?.overall}
            title={`What the score is made of${multi ? `: ${activeModel} ${current}` : `: ${current}`}`}
          />

          {rows.length ? (
            <Card title={multi ? `What each level buys with ${activeModel}` : "What each level buys"}>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-ink-400">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Level</th>
                      <th className="hidden py-2 pr-3 font-medium sm:table-cell">Steps</th>
                      <th className="py-2 pr-3 text-right font-medium">Tokens</th>
                      {canCost ? <th className="py-2 pr-3 text-right font-medium">Cost</th> : null}
                      <th className="py-2 pr-3 text-right font-medium">{metric === "overall" ? "Overall" : "Bugs caught"}</th>
                      <th className="py-2 text-right font-medium" title="Quality points gained per 10k extra tokens">
                        Gain per 10k
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-fade">
                    {active && active.baseline !== null ? (
                      <tr>
                        <td className="py-2 pr-3 text-ink-300">existing tests</td>
                        <td className="hidden py-2 pr-3 text-ink-400 sm:table-cell">0</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-ink-300">0</td>
                        {canCost ? <td className="py-2 pr-3 text-right tabular-nums text-ink-300">$0</td> : null}
                        <td className="py-2 pr-3 text-right tabular-nums text-ink-300">{active.baseline}</td>
                        <td />
                      </tr>
                    ) : null}
                    {rows.map(({ level, gain }) => (
                      <tr key={level.name}>
                        <td className="py-2 pr-3 font-semibold text-ink-100">{level.name}</td>
                        <td className="hidden py-2 pr-3 text-ink-400 sm:table-cell">
                          {data.level_definitions.find((d) => d.name === level.name)?.steps.length ?? ""}
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">{formatTokens(level.tokens)}</td>
                        {canCost ? (
                          <td className="py-2 pr-3 text-right tabular-nums">{level.cost_usd ? formatCost(level.cost_usd) : "-"}</td>
                        ) : null}
                        <td className="py-2 pr-3 text-right tabular-nums text-white">{level.quality}</td>
                        <td className="py-2 text-right tabular-nums text-brand-300">{gain}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          {multi ? (
            <Card title="Models compared">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-ink-400">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Model</th>
                      {(data.level_definitions ?? []).map((d) => (
                        <th key={d.name} className="py-2 pr-3 text-right font-medium">
                          {d.title}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-fade">
                    {series.map((s) => (
                      <tr key={s.model}>
                        <td className="py-2 pr-3 font-semibold text-ink-100">
                          <span aria-hidden className={`mr-2 inline-block h-2.5 w-2.5 rounded-full ${DOTS[s.color]}`} />
                          {s.model}
                        </td>
                        {(data.level_definitions ?? []).map((d) => {
                          const level = s.levels.find((l) => l.name === d.name);
                          return (
                            <td key={d.name} className="py-2 pr-3 text-right tabular-nums">
                              {level && level.quality !== null && level.quality !== undefined ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    setPickedModel(s.model);
                                    setPicked(d.name);
                                  }}
                                  className="text-white hover:text-brand-300"
                                  aria-label={`${s.model} ${d.name}: quality ${level.quality} at ${formatTokens(level.tokens)} tokens${level.cost_usd ? `, ${formatCost(level.cost_usd)}` : ""}`}
                                >
                                  {level.quality}
                                  <span className="ml-1 text-xs text-ink-400">
                                    {canCost && level.cost_usd ? formatCost(level.cost_usd) : formatTokens(level.tokens)}
                                  </span>
                                </button>
                              ) : (
                                <span className="text-ink-500">-</span>
                              )}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          {data.lines.length ? (
            <Card title="Recent runs" collapsible defaultOpen={false} collapsedSummary={`${data.lines.length} recorded`}>
              <ul className="divide-fade text-sm">
                {data.lines.slice(0, 12).map((line, index) => (
                  <li key={line.id ?? index} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2">
                    <span className="min-w-0 truncate font-mono text-xs text-ink-200">{line.target}</span>
                    <span className="text-xs text-ink-400">
                      {multi && line.model ? `${line.model} · ` : ""}
                      {line.level} · quality {line.quality ?? "?"} · {formatTokens(line.tokens)} tokens
                      {line.doubts ? ` · ${line.doubts} doubt${line.doubts === 1 ? "" : "s"}` : ""}
                      {line.source === "import" ? " · imported" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </div>
      )}
    </div>
  );
}
