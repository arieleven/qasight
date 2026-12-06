import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient, type WriteTestsEngines } from "../../lib/api-client";
import { Card } from "../../components/ui";

type EngineInfo = WriteTestsEngines["engines"][number];
type EngineId = "claude-code" | "qasight" | "coverup" | "pynguin" | "hypothesis";

export const ENGINE_QUERY_KEY = ["test-writing-engine"];
const QUERY_KEY = ENGINE_QUERY_KEY;

function isEngineId(value: string): value is EngineId {
  return value === "claude-code" || value === "qasight" || value === "coverup" || value === "pynguin" || value === "hypothesis";
}

/** What the saved settings stand for on the command line, flag by flag. */
export function engineCommand(engine: string, probe: boolean): string {
  return `qasight write-tests src/your_module.py --engine ${engine}${probe ? " --probe" : ""}`;
}

/**
 * Settings > Test writing: which engine `qasight write-tests` runs when no `--engine` is
 * given, and whether it adds the probe pass. Both are saved with the AI settings the CLI
 * reads; `QASIGHT_WRITE_TESTS_ENGINE` / `QASIGHT_WRITE_TESTS_PROBE` and the flags still win.
 */
export function EnginePicker() {
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: QUERY_KEY, queryFn: () => apiClient.getWriteTestsEngines() });
  const save = useMutation({
    mutationFn: (payload: { engine?: EngineId | "default"; probe?: boolean }) => apiClient.setWriteTestsEngine(payload),
    onSuccess: (data) => queryClient.setQueryData(QUERY_KEY, data)
  });
  const data = query.data;
  if (!data || !Array.isArray(data.engines) || data.engines.length === 0) return null;

  const fromEnv = data.engine_overridden ?? false;
  const probeFromEnv = data.probe_overridden ?? false;
  const pickedInUi = data.saved ?? null;

  return (
    <Card title="Engine" copy={false}>
      <p className="mb-3 text-sm text-ink-300">
        Which tool writes the tests when <code>qasight write-tests</code> gets no <code>--engine</code>. QASight scores every
        engine the same way, so you can compare them on the curve and with <code>qasight test-bench</code>.
      </p>
      <div role="radiogroup" aria-label="Test-writing engine" className="grid gap-2 sm:grid-cols-2">
        {data.engines.map((engine: EngineInfo) => {
          const checked = engine.id === data.selected;
          return (
            <button
              key={engine.id}
              type="button"
              role="radio"
              aria-checked={checked}
              disabled={save.isPending}
              onClick={() => {
                if (!isEngineId(engine.id) || engine.id === pickedInUi) return;
                save.mutate({ engine: engine.id });
              }}
              className={[
                "grid gap-1 rounded-xl border px-3 py-2 text-left transition-colors disabled:cursor-wait",
                checked ? "border-brand-400 bg-brand-500/15" : "border-white/15 hover:border-white/30"
              ].join(" ")}
            >
              <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-white">
                {engine.name}
                <code className="text-xs font-normal text-ink-400">{engine.id}</code>
                {engine.id === "claude-code" ? <span className="text-xs font-normal text-ink-400">built-in default</span> : null}
                {engine.id === pickedInUi ? <span className="text-xs font-normal text-brand-300">picked</span> : null}
                {!engine.uses_model ? <span className="text-xs font-normal text-ink-400">no model</span> : null}
              </span>
              <span className="text-xs text-ink-300">{engine.tagline}</span>
              <span className="text-xs text-ink-400">Needs {engine.needs}.</span>
              {engine.ready ? (
                <span className="text-xs text-brand-300">Ready on this machine</span>
              ) : (
                <span className="text-xs text-amber-300">Not ready here: {engine.not_ready_reason}</span>
              )}
            </button>
          );
        })}
      </div>

      <label className="mt-4 flex items-start gap-3 text-sm text-ink-200">
        <input
          type="checkbox"
          className="mt-1"
          checked={data.probe}
          disabled={save.isPending}
          onChange={(event) => save.mutate({ probe: event.target.checked })}
        />
        <span>
          <span className="font-semibold text-white">Add the probe pass</span>{" "}
          <span className="text-ink-300">
            (<code>--probe</code>): a second pass, planned without a model, for odd values, two options at once, near-miss
            negatives, machine constants and <code>pytest.raises</code> without <code>match=</code>. Any engine; costs one
            more round.
          </span>
        </span>
      </label>

      <div className="mt-4 grid gap-2">
        <code className="block overflow-x-auto rounded-lg bg-ink-950/80 px-3 py-2 text-xs text-brand-300">
          {engineCommand(data.selected, data.probe)}
        </code>
        <p className="text-xs text-ink-400">
          Now: {data.selected} ({data.selected_from}), probe {data.probe ? "on" : "off"} ({data.probe_from}). In CI or for an
          agent, set <code>{data.env_var}</code> and <code>{data.probe_env_var}=1</code>, or keep it with the project in{" "}
          <code>qasight.yaml</code>; a flag always wins. <code>qasight write-tests --engines</code> prints this list.
        </p>
        {data.yaml ? (
          <pre className="overflow-x-auto rounded-lg bg-ink-950/80 px-3 py-2 text-xs text-ink-200">{data.yaml}</pre>
        ) : null}
        {fromEnv || probeFromEnv ? (
          <p className="text-xs text-amber-300">
            {fromEnv ? `${data.selected_from} is set where this server runs (or in qasight.yaml), so it overrides the engine picked here. ` : ""}
            {probeFromEnv ? `${data.probe_from} is set, so it overrides the probe switch.` : ""}
          </p>
        ) : null}
        {pickedInUi && pickedInUi !== "claude-code" ? (
          <button
            type="button"
            onClick={() => save.mutate({ engine: "default" })}
            disabled={save.isPending}
            className="justify-self-start text-xs font-semibold text-ink-300 underline hover:text-white"
          >
            Go back to the built-in default
          </button>
        ) : null}
        {save.isError ? <p className="text-xs text-red-300">{String(save.error)}</p> : null}
      </div>
    </Card>
  );
}
