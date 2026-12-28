import type { Cve, ExploitationLevel, StageStatus } from "../api/types";

export interface CveFilter {
  query: string;
  exploitedOnly: boolean;
  kevOnly: boolean;
}

/** "None reported" and "Not stated" are different facts, and neither means safe. */
export const EXPLOITATION_VIEW: Record<ExploitationLevel, { pill: StageStatus; label: string }> = {
  confirmed: { pill: "fail", label: "Exploited" },
  suspected: { pill: "warn", label: "Suspected" },
  none: { pill: "unknown", label: "None reported" },
  unknown: { pill: "unknown", label: "Not stated" },
};

/** CVEs nobody could look for in our own logs. The register then says so, or says nothing. */
export const notCheckedInLogs = (cves: Cve[]): number =>
  cves.filter((c) => /^\s*$|^\s*(cannot confirm|could not be assessed)/i.test(c.observed)).length;

/**
 * Newest first, then highest CVSS: what the VM team would read first. A CVE with no score
 * yet leads its day, because not scored is not the same as low.
 */
export function filterCves(cves: Cve[], { query, exploitedOnly, kevOnly }: CveFilter): Cve[] {
  const needle = query.trim().toLowerCase();
  return cves
    .filter((c) => !exploitedOnly || c.exploited)
    .filter((c) => !kevOnly || c.kev_added !== null)
    .filter(
      (c) =>
        !needle ||
        [c.id, c.vendor, c.product, c.vuln_type, c.bulletin_id ?? "", c.hunt_id ?? ""]
          .join(" ")
          .toLowerCase()
          .includes(needle),
    )
    .sort(
      (a, b) =>
        (b.date_added ?? "").localeCompare(a.date_added ?? "") ||
        (b.cvss_score ?? Infinity) - (a.cvss_score ?? Infinity) || 0,
    );
}

/** Today as "YYYY-MM-DD" in UTC, the form the register's dates take. */
export const todayUtc = (now = new Date()): string => now.toISOString().slice(0, 10);

/** A KEV due date before today has passed; on the day itself it has not. */
export const kevPassed = (due: string, today: string): boolean => due < today;
