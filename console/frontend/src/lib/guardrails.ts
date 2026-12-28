import type { Deliverable, Guardrail, GuardrailCounts, GuardrailStatus, StageStatus } from "../api/types";

// The kinds the self check loop reads. A CVE brief is a table rendered by code from the register.
export const CHECKED_KINDS = new Set(["bulletin", "hunt", "hunt_report", "awareness"]);

/** The guardrail gates in the order the panel lists them, with the words a reader sees. */
export const GATES: { key: string; label: string }[] = [
  { key: "sources", label: "Every claim has a source that says it" },
  { key: "cve_facts", label: "Any CVE details match NVD" },
  { key: "house_rules", label: "House rules" },
  { key: "consistency", label: "Agrees with itself" },
  { key: "reasoning", label: "Bias and reasoning check" },
  { key: "wording", label: "Confidence wording (checked in code)" },
];

interface StatusView {
  pill: StageStatus;
  label: string;
}

/** Said wherever a pass is shown: the checker shares the writer's blind spots. */
export const AI_LIMIT =
  "A pass means the AI found nothing wrong, not that nothing is wrong. Claude writes and Claude checks, so both can miss the same thing.";

// "Passed", never "Verified": nobody outside the AI has verified it.
// Words, not just colour, so the state reads without colour vision.
export const STATUS_VIEW: Record<GuardrailStatus, StatusView> = {
  verified: { pill: "ok", label: "Passed AI check" },
  "self-corrected": { pill: "ok", label: "Fixed, then passed" },
  fixing: { pill: "unknown", label: "Checking" },
  "needs-human": { pill: "warn", label: "Needs you" },
  incomplete: { pill: "unknown", label: "Check incomplete" },
};

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

const unchecked = (g: Guardrail): number =>
  GATES.filter((gate) => (g.gates[gate.key] ?? "unchecked") === "unchecked").length;

/** One sentence that tells a reader, in seconds, whether to spend any more time here. */
export function headline(g: Guardrail): string {
  switch (g.status) {
    case "verified":
      return "The AI found no problems on the first check.";
    case "self-corrected":
      return `The AI found problems ${plural(g.corrections, "time", "times")}, fixed them, and then found no more.`;
    case "fixing":
      return "The AI is still correcting this document. The next run finishes the check.";
    case "incomplete":
      return g.stale
        ? "The document changed after the AI checked it, so the check no longer counts. The next run checks it again."
        : `The AI found no problems in what it checked, but ${unchecked(g)} of ${GATES.length} checks did not run.`;
    case "needs-human":
      return `The AI could not clear this after ${plural(g.rounds, "round", "rounds")}. The reasons are below.`;
  }
}

/** "3 rounds, 2 automatic fixes" */
export function roundsLine(g: Guardrail): string {
  const fixes = g.status === "needs-human" ? 0 : g.corrections;
  const parts = [plural(g.rounds, "check round", "check rounds")];
  if (fixes > 0) parts.push(plural(fixes, "automatic fix", "automatic fixes"));
  return parts.join(", ");
}

export const needsHuman = (items: Deliverable[]): Deliverable[] =>
  items.filter((d) => d.guardrail?.status === "needs-human");

/** Documents of a checked kind the loop has never read: a clean count says nothing about them. */
export const neverChecked = (items: Deliverable[]): number =>
  items.filter((d) => CHECKED_KINDS.has(d.kind) && !d.guardrail).length;

/** Flagged by the Reviewer before the fix loop existed: the loop has not judged them since. */
export const openFlags = (items: Deliverable[]): Deliverable[] =>
  items.filter((d) => !d.guardrail && d.review?.verdict === "flag");

/** "15 of 16 checked documents passed the AI check" for the overview. */
export function clearedLine(c: GuardrailCounts): string {
  const cleared = c.verified + c["self-corrected"];
  const total = cleared + c.fixing + c["needs-human"] + c.incomplete;
  return `${cleared} of ${plural(total, "checked document", "checked documents")} passed the AI check`;
}
