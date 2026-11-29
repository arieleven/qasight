import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";

import { apiClient, type MatrixCellItem } from "../../lib/api-client";
import { Card, EmptyState, PageHeader, Spinner } from "../../components/ui";
import { MuscleShrug } from "../../components/mascot";
import { formatPercent, formatRunTime } from "../../lib/format";
import { usePageTitle } from "../../lib/usePageTitle";
import { HardwareTabs, ParamSelect, WhereFilter } from "./HardwareTabs";
import { HowToTag } from "./HardwarePage";

const RUN_FIELDS = ["release", "branch", "commit", "cycle"];

function cellClasses(cell: MatrixCellItem): string {
  if (cell.state === "missing") return "border-dashed border-warn-500/50 bg-warn-500/5 text-warn-300";
  if (cell.state === "failed") return "border-danger-600/40 bg-danger-600/15 text-danger-200";
  return "border-success-600/40 bg-success-600/15 text-success-200";
}

function Cell({ cell }: { cell: MatrixCellItem }) {
  const title =
    cell.state === "missing"
      ? `${cell.row} · ${cell.col}: never run`
      : `${cell.row} · ${cell.col}: ${cell.passed} passed, ${cell.failed} failed, ${cell.skipped} skipped in ${cell.runs} run(s), last ${formatRunTime(cell.latest_at)}`;
  const body = (
    <span className={`flex h-14 flex-col items-center justify-center rounded-lg border text-sm ${cellClasses(cell)}`} title={title}>
      {cell.state === "missing" ? (
        <span className="font-semibold">missing</span>
      ) : (
        <>
          <span className="font-mono font-semibold">{formatPercent(cell.pass_rate)}</span>
          {cell.failed ? <span className="text-[11px]">{cell.failed} failed</span> : <span className="text-[11px] opacity-70">all passed</span>}
        </>
      )}
    </span>
  );
  // One run behind the cell: open it. Several (one per cycle): the cell stays a summary.
  return cell.run_ids.length === 1 ? (
    <Link to={`/runs/${encodeURIComponent(cell.run_ids[0])}`} className="block hover:opacity-90" aria-label={title}>
      {body}
    </Link>
  ) : (
    body
  );
}

function ExpectInput() {
  const [params, setParams] = useSearchParams();
  const current = params.get("expect") ?? "";
  const [text, setText] = useState(current);
  function apply(event: FormEvent) {
    event.preventDefault();
    const next = new URLSearchParams(params);
    if (text.trim()) next.set("expect", text.trim());
    else next.delete("expect");
    setParams(next);
  }
  return (
    <form onSubmit={apply} className="flex items-center gap-2">
      <label htmlFor="expect-cols" className="text-xs font-semibold uppercase tracking-wide text-ink-400">
        Must have
      </label>
      <input
        id="expect-cols"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={apply}
        placeholder="gen3,gen4,gen5"
        className="w-44 rounded-lg border border-white/10 bg-ink-900 px-3 py-1.5 font-mono text-sm text-white placeholder:text-ink-500"
      />
    </form>
  );
}

/** Pass rate per release x hardware (or any two keys); the cells never run show as missing. */
export function MatrixPage() {
  usePageTitle("Test matrix");
  const [params] = useSearchParams();
  const rows = params.get("rows") ?? "release";
  const cols = params.get("cols") ?? "hardware";
  const where = params.get("where") ?? "";
  const expect = params.get("expect") ?? "";
  const cycle = params.get("cycle") ?? "";
  const query = useQuery({
    queryKey: ["matrix", rows, cols, where, expect, cycle],
    queryFn: () => apiClient.getMatrix({ rows, cols, where, expect, cycle })
  });
  const data = query.data;
  const axes = [...RUN_FIELDS, ...(data?.keys ?? [])];
  const byCell = new Map((data?.cells ?? []).map((c) => [`${c.row}\u0000${c.col}`, c]));

  return (
    <div>
      <PageHeader title="Hardware" subtitle="Did this build pass on every hardware, protocol and site we support?" />
      <HardwareTabs />
      <div className="mb-6 flex flex-wrap items-center gap-4">
        <ParamSelect name="rows" label="Rows" options={axes} fallback="release" />
        <ParamSelect name="cols" label="Columns" options={axes} fallback="hardware" />
        <ExpectInput />
        <WhereFilter keys={data?.keys ?? []} />
      </div>
      {query.isLoading ? (
        <div className="flex items-center gap-2 text-sm text-ink-300">
          <Spinner /> Building the matrix…
        </div>
      ) : query.isError ? (
        <EmptyState mascot={<MuscleShrug />} title="Couldn't build the matrix" message={query.error instanceof Error ? query.error.message : undefined} />
      ) : !data || data.rows.length === 0 ? (
        <EmptyState
          mascot={<MuscleShrug />}
          title={`No results carry both ${rows} and ${cols}`}
          message={
            <>
              {data?.keys.length ? `Keys these results carry: ${data.keys.join(", ")}. ` : null}
              <HowToTag />
            </>
          }
        />
      ) : (
        <Card title={`${data.rows_by} × ${data.cols_by}: ${data.failing} failing, ${data.missing} missing`}>
          <div className="overflow-x-auto">
            <table className="w-full border-separate border-spacing-1.5 text-sm">
              <thead>
                <tr>
                  <th className="text-left text-xs font-semibold uppercase tracking-wide text-ink-400">{data.rows_by}</th>
                  {data.cols.map((col) => (
                    <th key={col} className="min-w-24 text-center font-mono text-xs font-semibold text-ink-200">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((row) => (
                  <tr key={row}>
                    <th scope="row" className="whitespace-nowrap pr-3 text-left font-mono font-semibold text-white">
                      {row}
                    </th>
                    {data.cols.map((col) => {
                      const cell = byCell.get(`${row}\u0000${col}`);
                      return <td key={col}>{cell ? <Cell cell={cell} /> : null}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs text-ink-400">
            Each cell is the latest run of each cycle in it, so a rerun replaces a red cell. Newest {data.rows_by} first.
          </p>
        </Card>
      )}
    </div>
  );
}
