// Shapes returned by console/backend. Keep in step with its to_dict() methods.

export type StageStatus = "ok" | "warn" | "fail" | "unknown";

export interface Stage {
  key: string;
  label: string;
  value: string;
  status: StageStatus;
  note: string;
}

export interface Session {
  label: string;
  started: string;
  ended: string;
  duration_s: number;
  cost_usd: number;
  turns: number;
  ok: boolean;
}

export interface Run {
  id: string;
  component: string;
  mode: string;
  kind: "scan" | "build only";
  started: string;
  ended: string;
  duration_s: number;
  cost_usd: number;
  ok: boolean;
  sessions: Session[];
}

export interface Summary {
  generated_at: string;
  counts: Record<string, number>;
  cves_tracked: number | null;
  total_cost_usd: number;
  run_days: number;
  last_scan: Run | null;
  stages: Stage[];
  /** How many documents ended in each self check state. */
  guardrails: GuardrailCounts;
}

export type DeliverableStatus = "ok" | "broken" | "unchecked";

export interface ReviewFinding {
  claim: string;
  problem: string;
  source: string;
}

/** The Reviewer's verdict on one document. Written by a model: render as text only. */
export interface Review {
  verdict: "pass" | "flag";
  summary: string;
  checked_at: string;
  findings: ReviewFinding[];
  /** The document changed after this review, so the verdict may be out of date. */
  stale: boolean;
}

/** "incomplete": it passed, but a check was skipped or the document changed afterwards. */
export type GuardrailStatus = "verified" | "self-corrected" | "fixing" | "needs-human" | "incomplete";
export type GateResult = "pass" | "flag" | "unchecked";
export type GuardrailCounts = Record<GuardrailStatus, number>;

/** The self check loop's outcome on one document. Issues are model text: render as text only. */
export interface Guardrail {
  status: GuardrailStatus;
  gates: Record<string, GateResult>;
  rounds: number;
  /** Rounds that failed before the last one: how many times the AI caught itself. */
  corrections: number;
  open_issues: string[];
  /** What the failed rounds found before it passed. Empty on records from before this was kept. */
  fixed_issues: string[];
  lint_warnings: number;
  updated_at: string;
  stale: boolean;
}

export interface Deliverable {
  id: string;
  kind: string;
  title: string;
  path: string;
  first_seen: string;
  modified: string;
  status: DeliverableStatus;
  problem: string | null;
  review: Review | null;
  guardrail: Guardrail | null;
}

/** A deliverable with its body as HTML. Untrusted: sanitize before rendering. */
export interface DeliverableDocument extends Deliverable {
  html: string;
  warnings: number;
  /** True when the backend can make a branded PDF with Word on this machine. */
  pdf: boolean;
}

export interface RunReport {
  name: string;
  /** Markdown rendered by the backend with raw HTML escaped. Still sanitize it. */
  html: string;
}

export interface RunDetail extends Run {
  stages: Stage[];
  written: Deliverable[];
  report: RunReport | null;
}

export type ExploitationLevel = "confirmed" | "suspected" | "none" | "unknown";

export interface Cve {
  id: string;
  vendor: string;
  product: string;
  vuln_type: string;
  cvss: string;
  cvss_score: number | null;
  kev_added: string | null;
  kev_due: string | null;
  exploitation: string;
  /** "none": a source reports none. "unknown": the register does not say. */
  exploitation_level: ExploitationLevel;
  exploited: boolean;
  relevance: string;
  hunt_id: string | null;
  bulletin_id: string | null;
  date_added: string | null;
  remediation: string;
  observed: string;
}

export interface CveRegister {
  register: string | null;
  cves: Cve[];
}

export type Channel = "email" | "teams" | "slack" | "other";

/** What the edit form sends. */
export interface StakeholderInput {
  name: string;
  role: string;
  team: string;
  /** Other names the reports use for this team, such as "Security Operations" for SOC. */
  also_known_as: string[];
  email: string;
  channel: Channel;
  /** Deliverable kinds this person gets every one of, such as "bulletin". */
  receives: string[];
  interests: string[];
  notes: string;
}

export interface Stakeholder extends StakeholderInput {
  id: string;
}

export interface StakeholderList {
  /** False until the first save; the list then lives in config/stakeholders.json. */
  exists: boolean;
  has_example: boolean;
  stakeholders: Stakeholder[];
}

export interface TeamAsk {
  name: string;
  questions: string[];
  /** IDs of the stakeholders whose team or other names match. */
  stakeholders: string[];
}

export interface Audience {
  reports: Record<string, { spec: string; teams: TeamAsk[] }>;
  /** Teams the reports name that nobody on the list covers, most named first. */
  unmatched: { team: string; reports: string[] }[];
}

/** The seven document colours, six digit hex without #, as company.json holds them. */
export interface Palette {
  primary: string;
  accent: string;
  text: string;
  muted: string;
  rule: string;
  tint: string;
  zebra: string;
}

/** What the Branding tab can change. The slug and images are changed elsewhere. */
export interface BrandInput {
  name: string;
  legal_name: string;
  department: string;
  /** The program the console belongs to, such as "Cyber Threat Intelligence". */
  program: string;
  /** The contact line in report footers. */
  contact: string;
  palette: Palette;
}

/** The company's brand, from config/companies/<slug>/company.json. */
export interface Brand extends BrandInput {
  slug: string;
  /** Colour tokens for each theme, by name without the --color- prefix, as #rrggbb. */
  light: Record<string, string>;
  dark: Record<string, string>;
  /** Changes whenever the file or an image changes, so cached images can be dropped. */
  version: string;
}

export type BrandImage = "logo" | "banner" | "symbol";

export interface ContrastCheck {
  label: string;
  foreground: string;
  background: string;
  ratio: number;
  needed: number;
  ok: boolean;
}

/** The console colours a palette gives, and every contrast check, before saving. */
export interface BrandPreview {
  light: Record<string, string>;
  dark: Record<string, string>;
  checks: ContrastCheck[];
  ok: boolean;
}

/** The person using the console, and what they may change. */
export interface Me {
  /** "off": one person on this machine, who may do everything. "oidc": signed in. */
  auth: "off" | "oidc";
  name: string;
  email: string;
  platform_admin: boolean;
  /** May add companies. */
  can_manage: boolean;
  /** Companies this person has a role in, beyond what a platform admin has everywhere. */
  roles: Record<string, "admin" | "viewer">;
  /** Sign in off only: the role the local user is acting as, for a demo. Null under sign in. */
  view_as: ViewAs | null;
}

/** A role the local console can act as. "platform" is the local user themself. */
export type ViewAs = { role: "platform"; company: null } | { role: "admin" | "viewer"; company: string };

/** One company the console can show. */
export interface Company {
  slug: string;
  name: string;
  program: string;
  /** Whether the pipeline has left any output for it yet. */
  has_runs: boolean;
}

export interface CompanyList {
  active: string;
  companies: Company[];
}

/** A new company: a copy of `source`'s brand, or the blank starter when null. */
export interface CompanyInput {
  name: string;
  slug: string;
  source: string | null;
}
