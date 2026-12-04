import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient, type WriteTestsCurve } from "../../lib/api-client";
import { Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { DemoExampleNote, useIsDemoExample } from "../../components/DemoExampleNote";
import { SettingsTabs } from "./SettingsTabs";

type Level = WriteTestsCurve["levels"][number];
type Fit = NonNullable<WriteTestsCurve["fit"]>;
type LevelName = "quick" | "balanced" | "max";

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
  return name === "quick" || name === "balanced" || name === "max";
}

/**
 * Tokens on x, quality on y. Each recorded run is a faint line; each level is a
 * point at its median, and the fitted curve shows the gains getting smaller as it
 * nears the dashed 100 line. Points are buttons: picking one shows what the level
 * runs and lets an admin make it the default.
 */
function CurveChart({
  data,
  picked,
  onPick
}: {
  data: WriteTestsCurve;
  picked: string;
  onPick: (name: string) => void;
}) {
  const W = useChartWidth();
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const maxTokens = niceMax(
    Math.max(
      ...data.levels.map((l) => l.tokens),
      ...data.lines.flatMap((line) => line.points.map((p) => p.tokens)),
      1
    ) * 1.08
  );
  const x = (t: number) => PAD.left + (t / maxTokens) * innerW;
  const y = (q: number) => PAD.top + innerH - (Math.max(0, Math.min(100, q)) / 100) * innerH;
  const curve = useMemo(() => {
    if (!data.fit) return null;
    const steps = 60;
    return Array.from({ length: steps + 1 }, (_, i) => {
      const t = (i / steps) * maxTokens;
      return `${i === 0 ? "M" : "L"}${x(t).toFixed(1)},${y(fitted(data.fit as Fit, t)).toFixed(1)}`;
    }).join(" ");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.fit, maxTokens, W]);
  const xTicks = tokenTicks(maxTokens, W === NARROW ? [3, 2] : [5, 4, 6, 3, 2]);
  const yTicks = [0, 25, 50, 75, 100];
  const standard = data.levels.filter((l) => l.standard && l.quality !== null && l.quality !== undefined);
  const others = data.levels.filter((l) => !l.standard && l.quality !== null && l.quality !== undefined);
  const describe = standard.map((l) => `${l.name} ${l.quality} at ${formatTokens(l.tokens)} tokens`).join(", ");

  return (
    <svg
      data-chart
      viewBox={`0 0 ${W} ${H}`}
      width="100%"
      role="group"
      aria-label={`Quality against tokens. ${data.baseline !== null && data.baseline !== undefined ? `Existing tests ${data.baseline}. ` : ""}${describe}`}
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
      <text x={W - PAD.right} y={y(100) - 7} className="fill-brand-300" fontSize={11} textAnchor="end">
        {W === NARROW ? "100: every bug caught" : "100: every planted bug caught"}
      </text>
      {xTicks.map((t) => (
        <text key={`x${t}`} x={x(t)} y={H - PAD.bottom + 18} className="fill-ink-400" fontSize={12} textAnchor="middle">
          {formatTokens(Math.round(t))}
        </text>
      ))}
      <text x={PAD.left + innerW / 2} y={H - 4} className="fill-ink-300" fontSize={12} textAnchor="middle">
        tokens per file
      </text>
      <text x={12} y={PAD.top + innerH / 2} className="fill-ink-300" fontSize={12} textAnchor="middle" transform={`rotate(-90 12 ${PAD.top + innerH / 2})`}>
        quality
      </text>

      {data.lines.map((line, index) =>
        line.points.length > 1 ? (
          <polyline
            key={line.id ?? index}
            points={line.points.map((p) => `${x(p.tokens).toFixed(1)},${y(p.quality).toFixed(1)}`).join(" ")}
            fill="none"
            className="stroke-white/15"
            pointerEvents="none"
            strokeWidth={1.25}
            strokeLinejoin="round"
          />
        ) : null
      )}
      {curve ? <path d={curve} fill="none" pointerEvents="none" className="stroke-brand-400" strokeWidth={2.5} strokeLinecap="round" /> : null}

      {data.baseline !== null && data.baseline !== undefined ? (
        <g pointerEvents="none">
          <circle cx={x(0)} cy={y(data.baseline)} r={5} className="fill-ink-300" />
          <text x={x(0) + 9} y={y(data.baseline) + 16} className="fill-ink-300" fontSize={12}>
            existing tests {data.baseline}
          </text>
        </g>
      ) : null}

      {others.map((level) => (
        <g key={`o-${level.name}`} pointerEvents="none">
          <circle cx={x(level.tokens)} cy={y(level.quality as number)} r={4} className="fill-ink-400" />
          <text x={x(level.tokens) + 7} y={y(level.quality as number) + 4} className="fill-ink-400" fontSize={11}>
            {level.name}
          </text>
        </g>
      ))}

      {standard.map((level) => {
        const active = level.name === picked;
        const cx = x(level.tokens);
        const cy = y(level.quality as number);
        const labelLeft = cx > W - PAD.right - (W === NARROW ? 90 : 120);
        return (
          <g
            key={level.name}
            role="button"
            tabIndex={0}
            aria-pressed={active}
            aria-label={`${level.name}: quality ${level.quality} at ${formatTokens(level.tokens)} tokens, ${level.runs} run${level.runs === 1 ? "" : "s"}`}
            className="cursor-pointer [&:focus-visible>circle:first-child]:stroke-white"
            style={{ outline: "none" }}
            onClick={() => onPick(level.name)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onPick(level.name);
              }
            }}
          >
            <circle cx={cx} cy={cy} r={16} className="fill-transparent stroke-transparent" strokeWidth={2} />
            <circle
              cx={cx}
              cy={cy}
              r={active ? 9 : 7}
              className={active ? "fill-brand-300 stroke-ink-950" : "fill-brand-500 stroke-ink-950"}
              strokeWidth={2}
            />
            {active ? <circle cx={cx} cy={cy} r={14} fill="none" className="stroke-brand-300/60" strokeWidth={2} /> : null}
            {/* Below the point: the curve rises to the right, so the space under it is free. */}
            <text
              x={labelLeft ? cx - 10 : cx + 10}
              y={cy + 26}
              textAnchor={labelLeft ? "end" : "start"}
              className={active ? "fill-white" : "fill-ink-200"}
              fontSize={13}
              fontWeight={600}
            >
              {level.name} {level.quality}
            </text>
          </g>
        );
      })}
    </svg>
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
  const query = useQuery({
    queryKey: ["test-writing-curve", target],
    queryFn: () => apiClient.getWriteTestsCurve(target || undefined)
  });
  const save = useMutation({
    mutationFn: (level: LevelName) => apiClient.setWriteTestsLevel(level, target || undefined),
    onSuccess: (data) => queryClient.setQueryData(["test-writing-curve", target], data)
  });
  const data = query.data;
  const current = picked ?? data?.selected ?? "balanced";
  const definition = data?.level_definitions.find((l) => l.name === current);
  const stepTitles = new Map((data?.step_definitions ?? []).map((s) => [s.id, s]));
  const measured = data?.levels.find((l) => l.name === current);
  const command = `qasight write-tests src/your_module.py --quality ${isLevelName(current) ? current : "balanced"}`;

  const rows: { level: Level; gain: string }[] = [];
  let previous: { tokens: number; quality: number } | null =
    data?.baseline !== null && data?.baseline !== undefined ? { tokens: 0, quality: data.baseline } : null;
  for (const level of data?.levels.filter((l) => l.standard) ?? []) {
    rows.push({ level, gain: gainPer10k(level, previous) });
    if (level.quality !== null && level.quality !== undefined) previous = { tokens: level.tokens, quality: level.quality };
  }

  return (
    <div>
      <PageHeader
        title="Settings"
        subtitle="Test writing: how much effort qasight write-tests spends on a file, and the quality it buys."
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
          <Card
            title="Tokens against quality"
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
                <p>No test-writing runs yet. One run at max gives the whole curve for that file:</p>
                <code className="block overflow-x-auto rounded-lg bg-ink-950/80 px-3 py-2 text-xs text-brand-300">
                  qasight write-tests src/your_module.py --quality max
                </code>
                <p className="text-xs">It uses your Claude Code login (no API key) or the model set on the AI tab.</p>
              </div>
            ) : (
              <>
                <p className="mb-3 text-sm text-ink-300">
                  Quality is the share of planted bugs the tests catch. Each step costs more tokens and adds less, so the
                  curve flattens toward 100. Pick a point to see what it runs.
                </p>
                <CurveChart data={data} picked={current} onPick={setPicked} />
                <p className="mt-2 text-xs text-ink-400">
                  {data.runs} run{data.runs === 1 ? "" : "s"}
                  {data.target ? ` on ${data.target}` : ""}. Points are medians; faint lines are single runs.
                </p>
              </>
            )}
          </Card>

          <Card title={definition ? `${definition.title}: ${definition.when}` : "Level"} copy={false}>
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
                {measured ? (
                  <p className="text-sm text-ink-200">
                    Median quality <strong className="text-white">{measured.quality}</strong> for{" "}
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
                  disabled={!isLevelName(current) || current === data.selected || save.isPending}
                  onClick={() => isLevelName(current) && save.mutate(current)}
                  className="rounded-xl bg-brand-500 px-4 py-2 text-sm font-semibold text-ink-950 transition-colors hover:bg-brand-400 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {current === data.selected ? "This is the default" : save.isPending ? "Saving…" : `Make ${current} the default`}
                </button>
                <p className="text-xs text-ink-400">
                  Used by <code>qasight write-tests</code> when no <code>--quality</code> is given. Now: {data.selected} (
                  {data.selected_from}).
                </p>
                {save.isError ? <p className="text-xs text-red-300">{String(save.error)}</p> : null}
              </div>
            </div>
          </Card>

          {rows.length ? (
            <Card title="What each level buys">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-ink-400">
                    <tr>
                      <th className="py-2 pr-3 font-medium">Level</th>
                      <th className="hidden py-2 pr-3 font-medium sm:table-cell">Steps</th>
                      <th className="py-2 pr-3 text-right font-medium">Tokens</th>
                      <th className="py-2 pr-3 text-right font-medium">Quality</th>
                      <th className="py-2 text-right font-medium" title="Quality points gained per 10k extra tokens">
                        Gain per 10k
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-fade">
                    {data.baseline !== null && data.baseline !== undefined ? (
                      <tr>
                        <td className="py-2 pr-3 text-ink-300">existing tests</td>
                        <td className="hidden py-2 pr-3 text-ink-400 sm:table-cell">0</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-ink-300">0</td>
                        <td className="py-2 pr-3 text-right tabular-nums text-ink-300">{data.baseline}</td>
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
                        <td className="py-2 pr-3 text-right tabular-nums text-white">{level.quality}</td>
                        <td className="py-2 text-right tabular-nums text-brand-300">{gain}</td>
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
