import { describe, expect, it } from "vitest";

import { CVES } from "../test/fixtures";
import { filterCves, notCheckedInLogs } from "./cves";

const NONE = { query: "", exploitedOnly: false, kevOnly: false };
const [older, high, low] = CVES.cves as [(typeof CVES.cves)[0], (typeof CVES.cves)[0], (typeof CVES.cves)[0]];

describe("CVE register reading", () => {
  it("puts a CVE with no score ahead of scored ones from the same day, not last", () => {
    const unscored = { ...low, id: "CVE-2026-0009", cvss_score: null };
    const alsoUnscored = { ...low, id: "CVE-2026-0010", cvss_score: null };
    expect(filterCves([older, low, high, unscored, alsoUnscored], NONE).map((c) => c.id)).toEqual([
      "CVE-2026-0009",
      "CVE-2026-0010",
      high.id,
      low.id,
      older.id,
    ]);
  });

  it("counts a CVE as not looked for when the register says so or says nothing", () => {
    const seen = { ...high, observed: "No hits in 30 days of Splunk web logs" };
    const failed = { ...high, observed: "Could not be assessed: connector unavailable" };
    expect(notCheckedInLogs([high, failed, { ...high, observed: "" }, seen])).toBe(3);
  });
});
