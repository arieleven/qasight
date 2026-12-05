import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { fitted, formatTokens, logTicks, TestWritingPage, tokenTicks, zoomedView } from "./TestWritingPage";

const CURVE = {"target": null, "runs": 3, "baseline": 18.0, "levels": [{"name": "write", "standard": true, "runs": 3, "tokens": 14200, "quality": 64.0, "cost_usd": null}, {"name": "review", "standard": true, "runs": 3, "tokens": 41500, "quality": 78.0, "cost_usd": null}, {"name": "bug-hunt", "standard": true, "runs": 3, "tokens": 96000, "quality": 85.0, "cost_usd": null}], "fit": {"baseline": 18.0, "scale": 3548.1, "power": 0.5123}, "lines": [{"id": "tw_example0", "created_at": "2026-12-04T00:00:00+00:00", "target": "app/cart.py", "level": "bug-hunt", "model": "made-up example, not a real AI answer", "source": "example", "quality": 85.0, "tokens": 96000, "doubts": 0, "points": [{"tokens": 0, "quality": 18.0, "after": "baseline", "level": null}, {"tokens": 14200, "quality": 64.0, "after": "write", "level": "write"}, {"tokens": 41500, "quality": 78.0, "after": "review", "level": "review"}, {"tokens": 96000, "quality": 85.0, "after": "bug-hunt", "level": "bug-hunt"}]}, {"id": "tw_example1", "created_at": "2026-12-04T00:00:00+00:00", "target": "app/pricing.py", "level": "bug-hunt", "model": "made-up example, not a real AI answer", "source": "example", "quality": 83.0, "tokens": 131000, "doubts": 1, "points": [{"tokens": 0, "quality": 9.0, "after": "baseline", "level": null}, {"tokens": 19800, "quality": 58.0, "after": "write", "level": "write"}, {"tokens": 55300, "quality": 74.0, "after": "review", "level": "review"}, {"tokens": 131000, "quality": 83.0, "after": "bug-hunt", "level": "bug-hunt"}]}, {"id": "tw_example2", "created_at": "2026-12-04T00:00:00+00:00", "target": "app/auth.py", "level": "bug-hunt", "model": "made-up example, not a real AI answer", "source": "example", "quality": 88.0, "tokens": 88500, "doubts": 0, "points": [{"tokens": 0, "quality": 30.0, "after": "baseline", "level": null}, {"tokens": 11900, "quality": 71.0, "after": "write", "level": "write"}, {"tokens": 36400, "quality": 82.0, "after": "review", "level": "review"}, {"tokens": 88500, "quality": 88.0, "after": "bug-hunt", "level": "bug-hunt"}]}], "selected": "review", "selected_from": "default", "level_definitions": [{"name": "write", "title": "Write and fix", "when": "every commit: the cheap steps, most of the gain", "steps": ["spec", "context", "examples", "write", "run_repair", "trust"]}, {"name": "review", "title": "Review and coverage", "when": "pull requests: adds a review and a coverage pass", "steps": ["spec", "context", "examples", "write", "run_repair", "trust", "self_review", "reviewer", "coverage"]}, {"name": "bug-hunt", "title": "Planted-bug hunt", "when": "before a release: adds the planted-bug passes", "steps": ["spec", "context", "examples", "write", "run_repair", "trust", "self_review", "reviewer", "coverage", "mutation", "attempts", "second_round"]}], "step_definitions": [{"id": "spec", "title": "Spec list", "what": "Turn the spec, ticket or the code's docstrings into a numbered list of behaviours.", "calls_model": true}, {"id": "context", "title": "Context packing", "what": "Give the model the file, its public names and the tests that already import it.", "calls_model": false}, {"id": "examples", "title": "Examples", "what": "Show one or two existing tests from the project so new tests match its style.", "calls_model": false}, {"id": "write", "title": "Write", "what": "Write one test file covering every behaviour on the list.", "calls_model": true}, {"id": "run_repair", "title": "Run and repair", "what": "Run the tests; for each failure decide whether the test or the code is wrong. Wrong tests are fixed; tests that show a likely bug stay red and are listed as doubts.", "calls_model": true}, {"id": "trust", "title": "Trust checks", "what": "Find tests with no assertion, constant assertions, new skips and swallowed errors, and fix them (calls the model only when something is found).", "calls_model": true}, {"id": "self_review", "title": "Self-review", "what": "Reread the tests against the spec list and fill the gaps.", "calls_model": true}, {"id": "reviewer", "title": "Reviewer model", "what": "A second model (or a second role) names bugs that would slip past the tests; the writer adds tests for them.", "calls_model": true}, {"id": "coverage", "title": "Coverage", "what": "Add tests for the lines and branches no test runs.", "calls_model": true}, {"id": "mutation", "title": "Planted bugs", "what": "Plant small bugs in the code and add tests for the ones no test catches (only half of the planted bugs; the other half is kept for the score).", "calls_model": true}, {"id": "attempts", "title": "More attempts", "what": "Write two more suites from scratch and keep the tests from them that catch bugs the suite misses.", "calls_model": true}, {"id": "second_round", "title": "Second round", "what": "Run the reviewer, coverage and planted-bug steps once more on what is left.", "calls_model": true}], "targets": ["app/auth.py", "app/cart.py", "app/pricing.py"]};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TestWritingPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("TestWritingPage", () => {
  it("fits a curve that flattens below 100", () => {
    const fit = { baseline: 18, scale: 3548.1, power: 0.5123 };
    expect(fitted(fit, 0)).toBeCloseTo(18);
    expect(fitted(fit, 14_200)).toBeGreaterThan(55);
    expect(fitted(fit, 10_000_000)).toBeLessThan(100);
    expect(formatTokens(41_500)).toBe("42k");
    expect(tokenTicks(150_000, [5, 4])).toEqual([0, 30_000, 60_000, 90_000, 120_000, 150_000]);
    expect(tokenTicks(120_000, [5, 4])).toEqual([0, 30_000, 60_000, 90_000, 120_000]);
  });

  it("zooms onto the range where the levels differ", () => {
    const view = zoomedView([89.7, 93.1, 93.1], [25_000, 69_000, 354_000], 400_000);
    expect(view.yMin).toBeGreaterThanOrEqual(80);
    expect(view.yMin).toBeLessThan(89.7);
    expect(view.yTicks[view.yTicks.length - 1]).toBe(100);
    expect(view.logX).toBe(true);
    expect(view.tMin).toBe(10_000);
    expect(logTicks(10_000, 400_000, 7)).toEqual([10_000, 20_000, 50_000, 100_000, 200_000]);
    expect(zoomedView([], [], 100_000)).toMatchObject({ yMin: 0, logX: false });
  });

  it("draws the level points and makes the picked one the default", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/ai/test-writing/level") && init?.method === "PUT") {
        expect(JSON.parse(String(init.body))).toEqual({ level: "bug-hunt" });
        return Promise.resolve({ ok: true, json: async () => ({ ...CURVE, selected: "bug-hunt", selected_from: "the level picked on the curve in the UI" }) });
      }
      return Promise.resolve({ ok: true, json: async () => CURVE });
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    const maxPoint = await screen.findByRole("button", { name: /^bug-hunt: quality 85/ });
    expect(screen.getByRole("button", { name: /^write: quality 64/ })).toBeInTheDocument();
    expect(screen.getByText(/existing tests: 18 \(below the zoomed range\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show from 0" }));
    expect(screen.getByText("existing tests 18")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zoom on the differences" }));
    fireEvent.click(maxPoint);
    expect(screen.getByRole("radio", { name: /Planted-bug hunt/ })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("button", { name: "Make bug-hunt the default" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "This is the default" })).toBeInTheDocument());
    vi.unstubAllGlobals();
  });

  it("draws one curve per model and saves the picked model and level together", async () => {
    const level = (name: string, tokens: number, quality: number) => ({ name, standard: true, runs: 1, tokens, quality, cost_usd: null });
    const MULTI = {
      ...CURVE,
      models: [
        { model: "haiku", runs: 1, baseline: 18, levels: [level("write", 40_000, 84), level("review", 120_000, 94), level("bug-hunt", 250_000, 100)], fit: { baseline: 18, scale: 9000, power: 0.6 } },
        { model: "opus", runs: 1, baseline: 18, levels: [level("write", 60_000, 97), level("review", 180_000, 100), level("bug-hunt", 400_000, 100)], fit: null }
      ],
      selected_model: "haiku"
    };
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/v1/ai/test-writing/level") && init?.method === "PUT") {
        expect(JSON.parse(String(init.body))).toEqual({ level: "write", model: "opus" });
        return Promise.resolve({ ok: true, json: async () => ({ ...MULTI, selected: "write", selected_model: "opus" }) });
      }
      return Promise.resolve({ ok: true, json: async () => MULTI });
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    expect(await screen.findByRole("radio", { name: /haiku/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("button", { name: /^haiku review: quality 94 at 120k tokens, 1 run/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^opus write: quality 97 at 60k tokens, 1 run/ }));
    expect(screen.getByRole("radio", { name: /opus/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Models compared")).toBeInTheDocument();
    expect(screen.getByText(/--quality write --model opus/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Make opus write the default" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "This is the default" })).toBeInTheDocument());
    vi.unstubAllGlobals();
  });

  it("puts cost on the x axis when every level has one and marks the best value", async () => {
    const level = (name: string, tokens: number, quality: number, cost_usd: number) => ({ name, standard: true, runs: 1, tokens, quality, cost_usd });
    const COSTED = {
      ...CURVE,
      models: [
        { model: "haiku", runs: 1, baseline: 18, levels: [level("write", 47_000, 93.1, 0.02), level("review", 128_000, 93.1, 0.05)], fit: null },
        { model: "opus", runs: 1, baseline: 18, levels: [level("write", 26_000, 93.1, 0.36), level("review", 354_000, 93.1, 4.97)], fit: null }
      ],
      best: {
        by: "cost",
        top_quality: 93.1,
        cheapest: { model: "haiku", level: "write", quality: 93.1, tokens: 47_000, cost_usd: 0.02 },
        dearest: { model: "opus", level: "review", quality: 93.1, tokens: 354_000, cost_usd: 4.97 },
        times: 248.5
      },
      selected_model: "opus"
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: async () => COSTED })));
    renderPage();

    expect(await screen.findByRole("radio", { name: "Cost" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("button", { name: /^haiku write: quality 93.1 at \$0.02, 1 run, best value/ })).toBeInTheDocument();
    expect(screen.getByText(/248.5× the price/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pick it" }));
    expect(screen.getByRole("radio", { name: /haiku/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText(/--quality write --model haiku/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Tokens" }));
    expect(screen.getByRole("button", { name: /^opus review: quality 93.1 at 354k tokens, 1 run/ })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("ranks on the overall score when every level has one and shows its parts", async () => {
    const level = (name: string, quality: number, overall: number, cost_usd: number) => ({
      name, standard: true, runs: 1, tokens: 100_000, quality, cost_usd, overall,
      components: { strength: quality, unseen: overall - 5, refactor: 90, first: 95, code: 80, lean: 85 }
    });
    const SCORED = {
      ...CURVE,
      models: [
        { model: "haiku", runs: 1, baseline: 18, levels: [level("write", 100, 80, 0.02)], fit: null },
        { model: "opus", runs: 1, baseline: 18, levels: [level("write", 100, 92, 4.97)], fit: null }
      ],
      score_parts: [
        { id: "strength", title: "Bugs caught (both bars)", weight: 30 },
        { id: "refactor", title: "Survives a refactor", weight: 15 },
        { id: "lock_in", title: "Doesn't cement a real bug", weight: 10 }
      ],
      best: {
        by: "cost", metric: "overall", top_quality: 92,
        cheapest: { model: "opus", level: "write", quality: 100, overall: 92, tokens: 100_000, cost_usd: 4.97 },
        dearest: null, times: null,
        cheaper: { model: "haiku", level: "write", quality: 100, overall: 80, tokens: 100_000, cost_usd: 0.02 }
      },
      selected: "write",
      selected_model: "opus"
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, json: async () => SCORED })));
    renderPage();

    expect(await screen.findByRole("radio", { name: "Overall score" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("button", { name: /^opus write: overall 92 at \$4.97, 1 run, best value/ })).toBeInTheDocument();
    expect(screen.getByText(/For half the price or less: haiku write, 80 for \$0.02/)).toBeInTheDocument();
    expect(screen.getByText("What the score is made of: opus write")).toBeInTheDocument();
    expect(screen.getByText("n/a")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: "Bugs caught" }));
    expect(screen.getByRole("button", { name: /^haiku write: quality 100 at \$0.02, 1 run$/ })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
