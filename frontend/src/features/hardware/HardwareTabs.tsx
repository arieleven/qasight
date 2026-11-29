import { useState, type FormEvent } from "react";
import { NavLink, useLocation, useSearchParams } from "react-router-dom";

const TABS = [
  { to: "/hardware", label: "Health", hint: "Pass rate, flaky tests and suspect machines per hardware, node or site" },
  { to: "/hardware/matrix", label: "Matrix", hint: "Pass rate per release x hardware, with the cells never run" },
  { to: "/hardware/perf", label: "Performance", hint: "Throughput, IOPS and latency against earlier releases on the same hardware" }
];

/** The three hardware views, one menu entry. The filter (?where=) carries over between them. */
export function HardwareTabs() {
  const { search } = useLocation();
  const where = new URLSearchParams(search).get("where");
  const keep = where ? `?${new URLSearchParams({ where })}` : "";
  return (
    <nav aria-label="Hardware views" className="-mt-2 mb-6 flex gap-1 border-b border-white/10 text-sm">
      {TABS.map((tab) => (
        <NavLink
          key={tab.to}
          to={`${tab.to}${keep}`}
          end
          title={tab.hint}
          className={({ isActive }) =>
            [
              "-mb-px border-b-2 px-3 py-2 font-semibold transition-colors",
              isActive ? "border-brand-400 text-white" : "border-transparent text-ink-300 hover:text-white"
            ].join(" ")
          }
        >
          {tab.label}
        </NavLink>
      ))}
    </nav>
  );
}

/** "Where" filter box: `hardware=gen4;node=node-0*`, kept in the address so a filtered view can be shared. */
export function WhereFilter({ keys }: { keys: string[] }) {
  const [params, setParams] = useSearchParams();
  const current = params.get("where") ?? "";
  const [text, setText] = useState(current);
  const [seen, setSeen] = useState(current);
  if (seen !== current) {
    setSeen(current);
    setText(current);
  }

  function apply(event: FormEvent) {
    event.preventDefault();
    const next = new URLSearchParams(params);
    if (text.trim()) next.set("where", text.trim());
    else next.delete("where");
    setParams(next);
  }

  return (
    <form onSubmit={apply} className="flex min-w-0 flex-1 flex-wrap items-center gap-2" role="search">
      <label htmlFor="where-filter" className="text-xs font-semibold uppercase tracking-wide text-ink-400">
        Where
      </label>
      <input
        id="where-filter"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={keys.length ? `${keys[0]}=…;${keys[1] ?? "site"}=…` : "hardware=gen4;node=node-0*"}
        className="min-w-0 flex-1 rounded-lg border border-white/10 bg-ink-900 px-3 py-1.5 font-mono text-sm text-white placeholder:text-ink-500 focus:border-brand-400"
        aria-describedby="where-help"
      />
      <button type="submit" className="rounded-lg border border-white/10 bg-ink-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-ink-700">
        Filter
      </button>
      <span id="where-help" className="sr-only">
        KEY=VALUE pairs separated by semicolons; commas for any of several values; * matches anything.
      </span>
    </form>
  );
}

/** A labelled select bound to one search parameter. */
export function ParamSelect({ name, label, options, fallback }: { name: string; label: string; options: string[]; fallback: string }) {
  const [params, setParams] = useSearchParams();
  const value = params.get(name) ?? fallback;
  const choices = options.includes(value) || !value ? options : [value, ...options];
  return (
    <label className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-ink-400">
      {label}
      <select
        value={value}
        onChange={(e) => {
          const next = new URLSearchParams(params);
          next.set(name, e.target.value);
          setParams(next);
        }}
        className="rounded-lg border border-white/10 bg-ink-900 px-2 py-1.5 text-sm normal-case tracking-normal text-white"
      >
        {choices.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}
