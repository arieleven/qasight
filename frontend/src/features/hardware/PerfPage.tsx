import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import { apiClient, type PerfItemModel } from "../../lib/api-client";
import { Badge, Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { MuscleShrug } from "../../components/mascot";
import { usePageTitle } from "../../lib/usePageTitle";
import { HardwareTabs, ParamSelect, WhereFilter } from "./HardwareTabs";
import { LineChart } from "./LineChart";

function num(value: number): string {
  return Math.abs(value) >= 1000 ? Math.round(value).toLocaleString("en-US") : String(Number(value.toPrecision(4)));
}

const VERDICT_TONE: Record<string, "danger" | "success" | "warn" | "neutral"> = {
  regressed: "danger",
  improved: "success",
  changed: "warn"
};

function Sparkline({ item }: { item: PerfItemModel }) {
  const values = item.points.map((p) => p.value);
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const line = values.map((v, i) => `${((i / (values.length - 1)) * 100).toFixed(1)},${(100 - ((v - min) / span) * 100).toFixed(1)}`).join(" ");
  const stroke = item.verdict === "regressed" ? "#f87171" : item.verdict === "improved" ? "#34d399" : "#60a5fa";
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="h-6 w-24" aria-hidden>
      <polyline points={line} fill="none" stroke={stroke} strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function SeriesCard({ cycle, item, by, where }: { cycle: string; item: PerfItemModel; by: string; where: string }) {
  const query = useQuery({
    queryKey: ["perf-series", cycle, item.key, item.metric, by, where],
    queryFn: () => apiClient.getPerfSeries({ cycle, key: item.key, metric: item.metric, by, where })
  });
  return (
    <Card title={`${item.name} · ${item.metric} per ${by}`} className="mt-6">
      {query.data ? (
        <LineChart
          unit={query.data.unit}
          label={`${item.name} ${item.metric} over time, one line per ${by}`}
          series={query.data.lines.map((line) => ({
            label: line.value,
            points: line.points.map((p) => ({ x: p.created_at, y: p.value, note: p.release ? `release ${p.release}` : undefined }))
          }))}
        />
      ) : query.isError ? (
        <p className="text-sm text-ink-400">Couldn&apos;t load this curve.</p>
      ) : (
        <Spinner />
      )}
      <p className="mt-2 text-xs text-ink-400">
        {item.better === "higher" ? "Higher is better." : item.better === "lower" ? "Lower is better." : ""} Each release is compared with the
        releases before it on the same {by}.
      </p>
    </Card>
  );
}

/** Performance numbers per test (throughput, IOPS, latency) against earlier releases on the same hardware. */
export function PerfPage() {
  usePageTitle("Performance");
  const [params, setParams] = useSearchParams();
  const where = params.get("where") ?? "";
  const cyclesQuery = useQuery({ queryKey: ["cycles"], queryFn: () => apiClient.listCycles() });
  const cycleNames = (cyclesQuery.data?.items ?? []).map((c) => c.name);
  const cycle = params.get("cycle") ?? cycleNames.find((n) => /perf|bench|fio/i.test(n)) ?? cycleNames[0] ?? "";
  const by = params.get("by") ?? "hardware";
  const selected = params.get("metric");
  const query = useQuery({
    queryKey: ["perf", cycle, where],
    queryFn: () => apiClient.getPerf({ cycle, where }),
    enabled: Boolean(cycle)
  });
  const data = query.data;
  const moved = (data?.items ?? []).filter((i) => i.verdict !== "ok" && i.verdict !== "new");
  const shown = moved.length ? moved : (data?.items ?? []).slice(0, 20);
  const chosen = shown.find((i) => `${i.key}|${i.metric}` === selected) ?? shown[0];

  function choose(item: PerfItemModel) {
    const next = new URLSearchParams(params);
    next.set("metric", `${item.key}|${item.metric}`);
    setParams(next, { replace: true });
  }

  return (
    <div>
      <PageHeader title="Hardware" subtitle="Did this release get slower? Each number against earlier releases on the same hardware." />
      <HardwareTabs />
      <div className="mb-6 flex flex-wrap items-center gap-4">
        {cycleNames.length ? <ParamSelect name="cycle" label="Cycle" options={cycleNames} fallback={cycle} /> : null}
        <ParamSelect name="by" label="Curves per" options={["hardware", "node", "site", "cluster"]} fallback="hardware" />
        <WhereFilter keys={[]} />
      </div>
      {query.isLoading || cyclesQuery.isLoading ? (
        <div className="flex items-center gap-2 text-sm text-ink-300">
          <Spinner /> Comparing numbers…
        </div>
      ) : query.isError ? (
        <EmptyState mascot={<MuscleShrug />} title="Couldn't load performance numbers" message={query.error instanceof Error ? query.error.message : undefined} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          mascot={<MuscleShrug />}
          title={`No performance numbers in ${cycle || "this project"} yet`}
          message={
            <>
              A test reports a number with a <code>metric.&lt;name&gt;</code> property, such as pytest&apos;s{" "}
              <code>record_property(&quot;metric.read_bw&quot;, &quot;1830 MB/s&quot;)</code>, or ingest a fio report written with{" "}
              <code>fio --output-format=json</code>.
            </>
          }
        />
      ) : (
        <>
          <Card title={`${data.release ? `Release ${data.release}: ` : ""}${data.regressions} slower, ${data.improvements} faster`}>
            <p className="mb-3 text-xs text-ink-400">
              {data.items.length} numbers; a change counts when it is over {data.threshold_pct}% and over twice the usual run-to-run spread.
              {moved.length ? "" : " Nothing moved: showing the first numbers."}
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-ink-400">
                  <tr>
                    <th className="py-2 pr-4 font-semibold">Test</th>
                    <th className="py-2 pr-4 font-semibold">Metric</th>
                    <th className="py-2 pr-4 font-semibold">Where</th>
                    <th className="py-2 pr-4 text-right font-semibold">Now</th>
                    <th className="py-2 pr-4 text-right font-semibold">Before</th>
                    <th className="py-2 pr-4 text-right font-semibold">Change</th>
                    <th className="py-2 pr-4 font-semibold">Trend</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {shown.map((i) => {
                    const active = chosen && i.key === chosen.key && i.metric === chosen.metric && i.environment === chosen.environment;
                    return (
                      <tr
                        key={`${i.key}-${i.metric}-${i.environment}`}
                        className={`cursor-pointer hover:bg-white/5 ${active ? "bg-white/5" : ""}`}
                        onClick={() => choose(i)}
                      >
                        <td className="py-2 pr-4">
                          <button type="button" className="text-left font-semibold text-brand-300 hover:underline" onClick={() => choose(i)}>
                            {i.name}
                          </button>
                        </td>
                        <td className="py-2 pr-4 font-mono text-xs text-ink-200">{i.metric}</td>
                        <td className="py-2 pr-4 font-mono text-xs text-ink-400">{i.environment || "-"}</td>
                        <td className="py-2 pr-4 text-right font-mono text-white">
                          {num(i.value)} <span className="text-ink-400">{i.unit}</span>
                        </td>
                        <td className="py-2 pr-4 text-right font-mono text-ink-300">{i.baseline == null ? "-" : num(i.baseline)}</td>
                        <td className="py-2 pr-4 text-right">
                          {i.change_pct == null ? (
                            <Badge>{i.verdict}</Badge>
                          ) : (
                            <Badge tone={VERDICT_TONE[i.verdict] ?? "neutral"}>
                              {i.change_pct > 0 ? "+" : ""}
                              {i.change_pct}% {i.verdict === "ok" ? "" : i.verdict}
                            </Badge>
                          )}
                        </td>
                        <td className="py-2 pr-4">
                          <Sparkline item={i} />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Card>
          {chosen ? <SeriesCard cycle={data.cycle} item={chosen} by={by} where={where} /> : null}
        </>
      )}
    </div>
  );
}
