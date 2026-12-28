import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { DeliverableDocument, Guardrail } from "../api/types";
import { AUDIENCE, COMPANIES, DELIVERABLES, DOCUMENT, ME, STAKEHOLDERS } from "../test/fixtures";

const answer = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));

function mockApi(doc: DeliverableDocument = DOCUMENT, people = STAKEHOLDERS, reports = DELIVERABLES) {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = String(input);
    if (url === "/api/companies") return answer(COMPANIES);
    if (url === "/api/me") return answer(ME);
    if (url.startsWith("/api/stakeholders")) return answer(people);
    if (url.startsWith("/api/audience")) return answer(AUDIENCE);
    if (url.startsWith("/api/deliverables/CTI26-137/html")) return answer(doc);
    return answer(reports);
  });
}

const STUCK: Guardrail = {
  status: "needs-human",
  gates: { sources: "flag" },
  rounds: 3,
  corrections: 0,
  open_issues: ["A source was taken down."],
  fixed_issues: [],
  lint_warnings: 0,
  updated_at: "2026-11-10T21:00:00",
  stale: false,
};

afterEach(() => {
  window.location.hash = "";
  // jsdom has no scrollIntoView; one test adds it, so take it away again.
  delete (Element.prototype as Partial<Element>).scrollIntoView;
});

describe("Reports page", () => {
  it("filters by kind with chips that show how many of each there are", async () => {
    window.location.hash = "#/reports";
    mockApi();
    render(<App />);
    const kinds = await screen.findByRole("group", { name: "Kind" });
    expect(within(kinds).getByRole("button", { name: /Bulletins 2/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("2 of 3 reports")).toBeInTheDocument();

    await userEvent.click(within(kinds).getByRole("button", { name: /Hunt packages 1/ }));
    expect(screen.getByText("1 of 3 reports")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Turla Exchange/ })).toBeInTheDocument();

    await userEvent.click(within(kinds).getByRole("button", { name: /All 3/ }));
    expect(screen.getByText("3 of 3 reports")).toBeInTheDocument();
  });

  it("points at a match in another kind instead of saying nothing matches", async () => {
    window.location.hash = "#/reports";
    mockApi(DOCUMENT, STAKEHOLDERS, DELIVERABLES.map((d) => (d.kind === "hunt" ? { ...d, guardrail: STUCK } : d)));
    render(<App />);
    await userEvent.selectOptions(await screen.findByLabelText("Status"), "needs-human");
    expect(screen.queryByRole("link", { name: /Turla Exchange/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "1 more match in other kinds. Show all." }));
    expect(screen.getByRole("link", { name: /Turla Exchange/ })).toBeInTheDocument();
  });

  it("sums up the checks and the audience above the document", async () => {
    window.location.hash = "#/reports/CTI26-137";
    mockApi();
    render(<App />);
    expect(await screen.findByText("Bulletins / CTI26-137")).toBeInTheDocument();
    expect(screen.getByText("Not run yet")).toBeInTheDocument();
    expect(screen.getByText("Not checked yet")).toBeInTheDocument();
    // SOC and Lab Operations are named; Jordan answers for SOC and Priya gets every bulletin.
    expect(await screen.findByText("2 teams, 2 people")).toBeInTheDocument();
  });

  it("says nobody is on file rather than counting zero people", async () => {
    window.location.hash = "#/reports/CTI26-137";
    mockApi(DOCUMENT, { ...STAKEHOLDERS, stakeholders: [] });
    render(<App />);
    expect(await screen.findByText("2 teams, nobody on file")).toBeInTheDocument();
  });

  it("scrolls to the detail from a tile without leaving the report", async () => {
    window.location.hash = "#/reports/CTI26-137";
    const scroll = vi.fn();
    Element.prototype.scrollIntoView = scroll;
    mockApi();
    render(<App />);
    await screen.findByRole("region", { name: "Intended for" });
    await userEvent.click(screen.getByRole("button", { name: "See who" }));
    expect(scroll).toHaveBeenCalledOnce();
    expect(window.location.hash).toBe("#/reports/CTI26-137");
  });

  it("keeps the reasons above the document when the AI could not clear it", async () => {
    window.location.hash = "#/reports/CTI26-137";
    mockApi({ ...DOCUMENT, guardrail: STUCK });
    render(<App />);
    const panel = await screen.findByRole("region", { name: "AI self check" });
    const document_ = screen.getByRole("region", { name: "Document" });
    expect(panel.compareDocumentPosition(document_) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(panel).getByText("A source was taken down.")).toBeInTheDocument();
  });
});
