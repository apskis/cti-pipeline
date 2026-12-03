import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { Run } from "../api/types";
import { COMPANIES, ME, RUN_DETAIL, RUNS } from "../test/fixtures";

const answer = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));

function mockApi(runs: Run[] = RUNS) {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = String(input);
    if (url === "/api/companies") return answer(COMPANIES);
    if (url === "/api/me") return answer(ME);
    if (url.startsWith("/api/runs/bulletin-scan-1")) return answer(RUN_DETAIL);
    return answer(runs);
  });
}

afterEach(() => {
  window.location.hash = "";
  // jsdom has no scrollIntoView; one test adds it, so take it away again.
  delete (Element.prototype as Partial<Element>).scrollIntoView;
});

describe("Runs page", () => {
  it("filters by component with chips that show how many runs each has", async () => {
    window.location.hash = "#/runs";
    mockApi();
    render(<App />);
    const chips = await screen.findByRole("group", { name: "Component" });
    expect(screen.getByText("3 runs, newest first")).toBeInTheDocument();

    await userEvent.click(within(chips).getByRole("button", { name: /Bulletin scan 2/ }));
    expect(screen.getByText("2 of 3 runs, newest first")).toBeInTheDocument();

    await userEvent.click(within(chips).getByRole("button", { name: /All 3/ }));
    expect(screen.getByText("3 runs, newest first")).toBeInTheDocument();
    // Nothing failed, so there is nothing to narrow to.
    expect(screen.queryByRole("button", { name: /Failed only/ })).toBeNull();
  });

  it("narrows to the failed runs", async () => {
    window.location.hash = "#/runs";
    mockApi(RUNS.map((r) => (r.id === "reporting-1" ? { ...r, ok: false } : r)));
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: /Failed only 1/ }));
    const list = screen.getByRole("region", { name: "Runs" });
    expect(within(list).getAllByRole("link")).toHaveLength(1);
    expect(within(list).getByText("Failed")).toBeInTheDocument();
  });

  it("sums up the run in tiles and scrolls to the detail without leaving it", async () => {
    window.location.hash = "#/runs/bulletin-scan-1";
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    mockApi();
    render(<App />);
    expect(await screen.findByText("Bulletin scan / Scan run / weekly")).toBeInTheDocument();
    expect(screen.getByText("by 2 agents")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "See them" }));
    await userEvent.click(screen.getByRole("button", { name: /Open the run report/ }));
    expect(scroll).toHaveBeenCalledTimes(2);
    expect(window.location.hash).toBe("#/runs/bulletin-scan-1");
    expect(screen.getByRole("region", { name: "Run report, scan-2026-11-10.md" })).toBeInTheDocument();
  });
});
