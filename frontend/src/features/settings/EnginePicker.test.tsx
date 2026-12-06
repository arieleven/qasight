import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EnginePicker, engineCommand } from "./EnginePicker";

const ENGINE = (id: string, ready = true) => ({
  id,
  name: id === "claude-code" ? "Claude Code" : id,
  tagline: `${id} writes tests.`,
  needs: "something",
  uses_model: id !== "pynguin",
  license: "MIT",
  url: "https://example.invalid",
  ready,
  not_ready_reason: ready ? null : `${id} is not installed`
});

function response(overrides: Record<string, unknown> = {}) {
  return {
    engines: [ENGINE("claude-code"), ENGINE("qasight"), ENGINE("coverup", false), ENGINE("pynguin", false)],
    selected: "claude-code",
    selected_from: "default",
    saved: null,
    probe: false,
    probe_from: "default",
    command: "qasight write-tests src/your_module.py --engine claude-code",
    env_var: "QASIGHT_WRITE_TESTS_ENGINE",
    probe_env_var: "QASIGHT_WRITE_TESTS_PROBE",
    ...overrides
  };
}

function renderPicker() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EnginePicker />
    </QueryClientProvider>
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("EnginePicker", () => {
  it("maps the settings onto the CLI line", () => {
    expect(engineCommand("qasight", true)).toBe("qasight write-tests src/your_module.py --engine qasight --probe");
    expect(engineCommand("pynguin", false)).toBe("qasight write-tests src/your_module.py --engine pynguin");
  });

  it("saves the picked engine and the probe switch", async () => {
    const bodies: unknown[] = [];
    let current = response();
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
        if (init?.method === "PUT") {
          const body = JSON.parse(String(init.body)) as { engine?: string; probe?: boolean };
          bodies.push(body);
          current = response({
            ...(body.engine ? { selected: body.engine, saved: body.engine, selected_from: "the engine picked in Settings > Test writing" } : { selected: current.selected, saved: current.saved }),
            probe: body.probe ?? current.probe
          });
        }
        return Promise.resolve({ ok: true, json: async () => current });
      })
    );
    renderPicker();

    expect(await screen.findByText("Not ready here: coverup is not installed")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Claude Code/ })).toHaveAttribute("aria-checked", "true");

    fireEvent.click(screen.getByRole("radio", { name: /^qasight/ }));
    await waitFor(() => expect(screen.getByRole("radio", { name: /^qasight/ })).toHaveAttribute("aria-checked", "true"));
    expect(bodies[0]).toEqual({ engine: "qasight" });

    fireEvent.click(screen.getByRole("checkbox", { name: /probe pass/ }));
    await waitFor(() => expect(screen.getByText(/--engine qasight --probe/)).toBeInTheDocument());
    expect(bodies[1]).toEqual({ probe: true });

    fireEvent.click(screen.getByRole("button", { name: "Go back to the built-in default" }));
    await waitFor(() => expect(bodies[2]).toEqual({ engine: "default" }));
  });

  it("says when the environment overrides the pick", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          json: async () => response({ selected: "pynguin", selected_from: "QASIGHT_WRITE_TESTS_ENGINE", saved: "qasight", engine_overridden: true })
        })
      )
    );
    renderPicker();
    expect(await screen.findByText(/overrides the engine picked here/)).toBeInTheDocument();
  });
});
