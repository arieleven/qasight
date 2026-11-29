import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LineChart, SERIES_COLORS } from "./LineChart";

describe("LineChart", () => {
  const series = [
    { label: "node-03", points: [{ x: 1_700_000_000, y: 98 }, { x: 1_700_086_400, y: 97 }] },
    { label: "node-07", emphasis: true, points: [{ x: 1_700_000_000, y: 40 }, { x: 1_700_086_400, y: 35 }] }
  ];

  it("lists every value for screen readers", () => {
    render(<LineChart series={series} unit="%" label="Daily pass rate per node" />);
    const img = screen.getByRole("img");
    expect(img.getAttribute("aria-label")).toMatch(/^Daily pass rate per node\. node-03: .*98%.*node-07: .*35%/);
  });

  it("draws the suspect line red and no other line red", () => {
    const { container } = render(<LineChart series={series} unit="%" label="x" />);
    const strokes = [...container.querySelectorAll("polyline")].map((p) => p.getAttribute("stroke"));
    expect(strokes).toEqual([SERIES_COLORS[0], "#f87171"]);
    expect(SERIES_COLORS).not.toContain("#f87171");
  });

  it("says so when there is nothing to draw", () => {
    render(<LineChart series={[]} unit="%" label="x" />);
    expect(screen.getByText("Nothing to draw yet.")).toBeTruthy();
  });
});
