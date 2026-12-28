import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Guardrail } from "../api/types";
import { filterDeliverables } from "../lib/filter";
import { AI_LIMIT, clearedLine, headline, needsHuman, neverChecked, openFlags, roundsLine } from "../lib/guardrails";
import { DELIVERABLES } from "../test/fixtures";
import GuardrailPanel, { GuardrailBadge } from "./Guardrail";

const PASS_GATES = {
  sources: "pass",
  cve_facts: "pass",
  house_rules: "pass",
  consistency: "pass",
  reasoning: "pass",
  wording: "pass",
} as const;

const FIXED: Guardrail = {
  status: "self-corrected",
  gates: { ...PASS_GATES },
  rounds: 2,
  corrections: 1,
  open_issues: [],
  fixed_issues: ["The source says 2 victims, not 3."],
  lint_warnings: 0,
  updated_at: "2026-11-19T20:30:00Z",
  stale: false,
};

const STUCK: Guardrail = {
  ...FIXED,
  status: "needs-human",
  gates: { ...PASS_GATES, sources: "flag" },
  rounds: 3,
  corrections: 2,
  fixed_issues: [],
  open_issues: ["The only source for the victim count was taken down."],
};

describe("guardrail copy", () => {
  it("says in one sentence whether a human is needed", () => {
    expect(headline({ ...FIXED, status: "verified", rounds: 1, corrections: 0 })).toMatch(/first check/);
    expect(headline(FIXED)).toBe(
      "The AI found problems 1 time, fixed them, and then found no more.",
    );
    expect(headline(STUCK)).toBe("The AI could not clear this after 3 rounds. The reasons are below.");
  });

  it("says a check was skipped or is out of date instead of calling it a pass", () => {
    const partial = { ...FIXED, status: "incomplete" as const, gates: { sources: "pass" as const } };
    expect(headline(partial)).toBe(
      "The AI found no problems in what it checked, but 5 of 6 checks did not run.",
    );
    expect(headline({ ...partial, stale: true })).toMatch(/changed after the AI checked it/);
  });

  it("counts the documents the check never read, only for kinds it reads", () => {
    const brief = { ...DELIVERABLES[0]!, kind: "cve_brief" };
    expect(neverChecked([...DELIVERABLES, brief])).toBe(3);
    expect(neverChecked(DELIVERABLES.map((d) => ({ ...d, guardrail: FIXED })))).toBe(0);
  });

  it("keeps an old Reviewer flag open until the loop has judged the document", () => {
    const review = { verdict: "flag" as const, summary: "", checked_at: "", findings: [], stale: false };
    const flagged = { ...DELIVERABLES[0]!, review };
    expect(openFlags([flagged, DELIVERABLES[1]!])).toEqual([flagged]);
    expect(openFlags([{ ...flagged, guardrail: FIXED }])).toEqual([]);
  });

  it("counts automatic fixes only when they worked", () => {
    expect(roundsLine(FIXED)).toBe("2 check rounds, 1 automatic fix");
    expect(roundsLine(STUCK)).toBe("3 check rounds");
  });

  it("uses no hyphens or dashes in what a reader sees", () => {
    const copy = [headline(FIXED), headline(STUCK), roundsLine(FIXED), clearedLine({ verified: 1, "self-corrected": 1, fixing: 0, "needs-human": 1, incomplete: 0 }), AI_LIMIT];
    expect(copy.filter((t) => /[-‐-―]/.test(t))).toEqual([]);
  });

  it("reports how much passed out of what was checked", () => {
    expect(clearedLine({ verified: 12, "self-corrected": 3, fixing: 0, "needs-human": 1, incomplete: 2 })).toBe(
      "15 of 18 checked documents passed the AI check",
    );
  });
});

describe("GuardrailPanel", () => {
  it("shows the reasons and the failed gate only when the AI could not clear it", () => {
    render(<GuardrailPanel kind="bulletin" guardrail={STUCK} />);
    const panel = screen.getByRole("region", { name: "AI self check" });
    expect(within(panel).getByText(/taken down/)).toBeInTheDocument();
    expect(within(panel).getByText("Needs you")).toBeInTheDocument();
    expect(within(panel).getByText(": failed")).toBeInTheDocument();
  });

  it("lists every gate as passed for a corrected document, with no reasons", () => {
    render(<GuardrailPanel kind="hunt" guardrail={FIXED} />);
    const gates = screen.getByRole("list", { name: "Guardrails" });
    expect(within(gates).getAllByRole("listitem")).toHaveLength(6);
    expect(within(gates).getAllByText(": passed")).toHaveLength(6);
    expect(screen.getByText("Fixed, then passed")).toBeInTheDocument();
    // What it fixed and what a pass is worth are both on screen, not taken on trust.
    expect(screen.getByRole("list", { name: "Fixed problems" })).toHaveTextContent("2 victims, not 3");
    expect(screen.getByText(AI_LIMIT)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Needs you" })).not.toBeInTheDocument();
  });

  it("shows the self check for a hunt report", () => {
    render(<GuardrailPanel kind="hunt_report" guardrail={FIXED} />);
    expect(screen.getByText("Fixed, then passed")).toBeInTheDocument();
  });

  it("says when a document has not been checked, and stays out of the CVE brief", () => {
    const { rerender } = render(<GuardrailPanel kind="awareness" guardrail={null} />);
    expect(screen.getByText(/Not through the AI self check yet/)).toBeInTheDocument();
    rerender(<GuardrailPanel kind="cve_brief" guardrail={null} />);
    expect(screen.queryByText(/self check/)).not.toBeInTheDocument();
  });

  it("renders nothing as a badge without a record", () => {
    const { container } = render(<GuardrailBadge guardrail={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Needs you filter", () => {
  it("keeps only the documents the AI could not clear", () => {
    const items = DELIVERABLES.map((d, i) => ({ ...d, guardrail: i === 2 ? STUCK : FIXED }));
    expect(filterDeliverables(items, "all", "needs-human", "").map((d) => d.id)).toEqual(["TH26-54"]);
    expect(needsHuman(items).map((d) => d.id)).toEqual(["TH26-54"]);
  });
});
