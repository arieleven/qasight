import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";

import { apiClient, type CurvePointItem, type HardwareResponse, type HardwareValueItem } from "../../lib/api-client";
import { Badge, Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { MuscleShrug } from "../../components/mascot";
import { countLabel, formatPercent, formatRunTime, testPath } from "../../lib/format";
import { usePageTitle } from "../../lib/usePageTitle";
import { HardwareTabs, ParamSelect, WhereFilter } from "./HardwareTabs";
import { LineChart, type LineSeries } from "./LineChart";

export function HowToTag() {
  return (
    <>
      Record what each run ran on with <code>--env hardware=gen4</code> on <code>qasight run</code> or <code>qasight ingest</code>, and
      what each test ran on with a JUnit property, such as pytest&apos;s <code>record_property(&quot;node&quot;, &quot;node-07&quot;)</code>.
      Lab machines taken with <code>qasight lease</code> are recorded by themselves, and <code>TESTO_SITE</code> names the site.
    </>
  );
}

function Loading({ text }: { text: string }) {
  return (
    <div className="flex items-center gap-2 text-sm text-ink-300">
      <Spinner /> {text}
    </div>
  );
}

function PassBar({ value }: { value: number | null }) {
  const pct = value ?? 0;
  const tone = value == null ? "bg-ink-600" : pct >= 95 ? "bg-success-500" : pct >= 80 ? "bg-warn-500" : "bg-danger-500";
  return (
    <span className="flex items-center gap-2">
      <span className="h-1.5 w-20 overflow-hidden rounded-full bg-white/10" aria-hidden>
        <span className={`block h-full ${tone}`} style={{ width: `${pct}%` }} />
      </span>
      <span className="font-mono text-xs text-ink-200">{formatPercent(value)}</span>
    </span>
  );
}

function curveSeries(curve: CurvePointItem[], values: HardwareValueItem[]): LineSeries[] {
  const suspects = new Set(values.filter((v) => v.suspect).map((v) => v.value));
  const order = values.map((v) => v.value);
  const byValue = new Map<string, CurvePointItem[]>();
  for (const point of curve) byValue.set(point.value, [...(byValue.get(point.value) ?? []), point]);
  return order
    .filter((value) => byValue.has(value))
    .slice(0, 8)
    .map((value) => ({
      label: value,
      emphasis: suspects.has(value),
      points: (byValue.get(value) ?? [])
        .filter((p) => p.pass_rate != null)
        .map((p) => ({
          x: Date.parse(`${p.day}T12:00:00Z`) / 1000,
          y: p.pass_rate ?? 0,
          note: `${p.passed} passed, ${p.failed} failed`
        }))
    }));
}

function Suspects({ data }: { data: HardwareResponse }) {
  const suspects = data.values.filter((v) => v.suspect);
  if (suspects.length === 0) return null;
  return (
    <div className="mb-6 rounded-2xl border border-danger-600/40 bg-danger-600/10 p-4" role="alert">
      <p className="text-sm font-semibold text-danger-200">
        {countLabel(suspects.length, `suspect ${data.key}`)}: check {suspects.length === 1 ? "it" : "them"} before blaming the code.
      </p>
      <ul className="mt-2 space-y-1 text-sm text-ink-100">
        {suspects.map((v) => (
          <li key={v.value}>
            <span className="font-mono font-semibold text-white">{v.value}</span> {v.suspect_reason}.
            {v.failing_tests.length ? <span className="text-ink-300"> Most failures: {v.failing_tests.slice(0, 3).join(", ")}.</span> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Test health per hardware, node, site or any other key the results carry. */
export function HardwarePage() {
  usePageTitle("Hardware");
  const [params] = useSearchParams();
  const by = params.get("by") ?? "";
  const where = params.get("where") ?? "";
  const cycle = params.get("cycle") ?? "";
  const query = useQuery({
    queryKey: ["hardware", by, where, cycle],
    queryFn: () => apiClient.getHardware({ by, where, cycle })
  });
  const data = query.data;

  return (
    <div>
      <PageHeader title="Hardware" subtitle="Is a machine making tests fail? Pass rate, flaky tests and suspects per hardware, node or site." />
      <HardwareTabs />
      <div className="mb-6 flex flex-wrap items-center gap-4">
        {data && data.keys.length > 0 ? <ParamSelect name="by" label="Split by" options={data.keys} fallback={data.key} /> : null}
        <WhereFilter keys={data?.keys ?? []} />
      </div>
      {query.isLoading ? (
        <Loading text="Reading results…" />
      ) : query.isError ? (
        <EmptyState mascot={<MuscleShrug />} title="Couldn't load hardware health" message={query.error instanceof Error ? query.error.message : undefined} />
      ) : !data || !data.key || data.values.length === 0 ? (
        <EmptyState mascot={<MuscleShrug />} title="No hardware recorded on these results yet" message={<HowToTag />} />
      ) : (
        <>
          <Suspects data={data} />
          <Card title={`Per ${data.key}`}>
            <p className="mb-3 text-xs text-ink-400">
              {data.results_analyzed.toLocaleString("en-US")} results in {countLabel(data.runs_analyzed, "run")}
              {data.cycle ? ` of ${data.cycle}` : " of every cycle"}
              {data.where ? `, where ${data.where}` : ""}
              {data.untagged ? `. ${data.untagged.toLocaleString("en-US")} results have no ${data.key}.` : "."}
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase tracking-wide text-ink-400">
                  <tr>
                    <th className="py-2 pr-4 font-semibold">{data.key}</th>
                    <th className="py-2 pr-4 font-semibold">Pass rate</th>
                    <th className="py-2 pr-4 text-right font-semibold">Failed</th>
                    <th className="py-2 pr-4 text-right font-semibold">Flaky</th>
                    <th className="py-2 pr-4 text-right font-semibold">Runs</th>
                    <th className="py-2 pr-4 font-semibold">Last seen</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {data.values.map((v) => (
                    <tr key={v.value} className={v.suspect ? "bg-danger-600/5" : undefined}>
                      <td className="py-2 pr-4">
                        <span className="font-mono font-semibold text-white">{v.value}</span>{" "}
                        {v.suspect ? <Badge tone="danger">suspect</Badge> : null}
                      </td>
                      <td className="py-2 pr-4">
                        <PassBar value={v.pass_rate} />
                      </td>
                      <td className={`py-2 pr-4 text-right font-mono ${v.failed ? "text-danger-300" : "text-ink-300"}`}>{v.failed}</td>
                      <td className={`py-2 pr-4 text-right font-mono ${v.flaky ? "text-warn-300" : "text-ink-300"}`}>{v.flaky}</td>
                      <td className="py-2 pr-4 text-right font-mono text-ink-300">{v.runs}</td>
                      <td className="py-2 pr-4 text-xs text-ink-400">{formatRunTime(v.last_seen)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <Card title={`Pass rate per day, per ${data.key}`} className="mt-6">
            <LineChart series={curveSeries(data.curve, data.values)} unit="%" label={`Daily pass rate per ${data.key}`} />
          </Card>
          {data.only_here.length > 0 ? (
            <Card title={`Fails only on one ${data.key}: hardware-specific, not flaky`} className="mt-6">
              <ul className="divide-fade">
                {data.only_here.slice(0, 30).map((o) => (
                  <li key={`${o.cycle}-${o.key}-${o.value}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2.5">
                    <span className="min-w-0">
                      <Link to={testPath(o.cycle, o.key)} className="font-semibold text-brand-300 hover:underline">
                        {o.name}
                      </Link>
                      {o.message ? <span className="block truncate font-mono text-xs text-ink-400">{o.message}</span> : null}
                    </span>
                    <span className="flex flex-wrap items-baseline gap-x-3 text-xs text-ink-300">
                      <Badge tone="danger">
                        failed {o.failed_here}/{o.ran_here} on {o.value}
                      </Badge>
                      <span>
                        passed {o.passed_elsewhere}/{o.ran_elsewhere} elsewhere
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
        </>
      )}
    </div>
  );
}
