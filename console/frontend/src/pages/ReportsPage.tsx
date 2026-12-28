import clsx from "clsx";
import { ArrowLeft, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { useDeliverables } from "../api/client";
import type { DeliverableStatus } from "../api/types";
import DocStatus from "../components/DocStatus";
import { GuardrailBadge } from "../components/Guardrail";
import LoadState from "../components/LoadState";
import StatusPill from "../components/StatusPill";
import ReportReader from "../components/ReportReader";
import { filterDeliverables, type StatusFilter } from "../lib/filter";
import { formatDay } from "../lib/format";
import { KIND_LABELS, kindLabel } from "../lib/kinds";
import { reportHref } from "../lib/route";

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "Any status" },
  { value: "needs-human", label: "Needs you (AI could not clear it)" },
  { value: "ok", label: "File intact" },
  { value: "broken", label: "File broken" },
  { value: "unchecked", label: "File not checked" },
  { value: "flagged", label: "Flagged by the Reviewer" },
];

const fieldClass = "rounded-md border border-line bg-surface px-2 py-1.5 text-sm";

const isStatus = (value: string): value is StatusFilter =>
  STATUS_OPTIONS.some((o) => o.value === value);

const ReportsPage = ({ selected }: { selected: string | null }) => {
  const deliverables = useDeliverables();
  const [kind, setKind] = useState("bulletin");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [query, setQuery] = useState("");

  const items = deliverables.data;
  const kinds = useMemo(() => {
    const present = new Set((items ?? []).map((d) => d.kind));
    const known = Object.keys(KIND_LABELS).filter((k) => present.has(k));
    const other = [...present].filter((k) => !(k in KIND_LABELS)).sort();
    return [...known, ...other];
  }, [items]);
  const counts = useMemo(() => {
    const byKind = new Map<string, number>();
    for (const d of items ?? []) byKind.set(d.kind, (byKind.get(d.kind) ?? 0) + 1);
    return byKind;
  }, [items]);
  const shown = useMemo(
    () => filterDeliverables(items ?? [], kind, status, query),
    [items, kind, status, query],
  );
  // The kind chip starts on bulletins, so "no match" there can hide a hunt that needs you.
  const elsewhere = useMemo(
    () => filterDeliverables(items ?? [], "all", status, query).length - shown.length,
    [items, status, query, shown],
  );

  if (!items) {
    return <LoadState error={deliverables.error} onRetry={() => void deliverables.refetch()} />;
  }

  const showStatus = (s: DeliverableStatus) => s === "broken";

  return (
    <div className="grid gap-6 md:grid-cols-[21rem_minmax(0,1fr)]">
      {/* On a phone the list and the reader take turns; side by side from tablet width. */}
      <section
        aria-label="Reports"
        className={clsx("self-start rounded-xl border border-line bg-surface", selected && "hidden md:block")}
      >
        <div className="flex flex-col gap-3 border-b border-line p-4">
          <h3 className="font-semibold">Library</h3>
          <label className="sr-only" htmlFor="report-search">
            Search reports
          </label>
          <div className="relative">
            <Search aria-hidden size={16} className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-faint" />
            <input
              id="report-search"
              type="search"
              placeholder="Search by ID or title"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className={clsx(fieldClass, "w-full pl-8")}
            />
          </div>
          <div role="group" aria-label="Kind" className="flex flex-wrap gap-1.5">
            {[...kinds, "all"].map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={kind === k}
                onClick={() => setKind(k)}
                className={clsx(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs",
                  kind === k
                    ? "border-accent/60 bg-accent-soft font-medium text-accent-soft-ink"
                    : "border-line text-muted hover:bg-raised hover:text-ink",
                )}
              >
                {k === "all" ? "All" : kindLabel(k)}
                <span className="font-mono text-faint">{k === "all" ? items.length : (counts.get(k) ?? 0)}</span>
              </button>
            ))}
          </div>
          <label className="sr-only" htmlFor="report-status">
            Status
          </label>
          <select
            id="report-status"
            value={status}
            onChange={(e) => isStatus(e.target.value) && setStatus(e.target.value)}
            className={fieldClass}
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <p className="font-mono text-xs text-faint" aria-live="polite">
            {shown.length} of {items.length} reports
          </p>
          {elsewhere > 0 && (status !== "all" || query.trim() !== "") && (
            <button
              type="button"
              onClick={() => setKind("all")}
              className="self-start text-xs text-accent underline underline-offset-2 hover:text-ink"
            >
              {elsewhere} more {elsewhere === 1 ? "match" : "matches"} in other kinds. Show all.
            </button>
          )}
        </div>
        <ul className="max-h-[70vh] overflow-y-auto">
          {shown.map((d) => (
            <li key={d.id} className="border-b border-line last:border-b-0">
              <a
                href={reportHref(d.id)}
                aria-current={d.id === selected ? "page" : undefined}
                className={clsx(
                  "block border-l-[3px] px-3 py-2.5 hover:bg-raised",
                  d.id === selected ? "border-accent bg-accent-soft" : "border-transparent",
                )}
              >
                <span className="flex items-center justify-between gap-2 text-xs text-faint">
                  <span className="font-mono">
                    {d.id} · {formatDay(d.first_seen)}
                  </span>
                  <span className="flex gap-1">
                    {d.guardrail ? (
                      <GuardrailBadge guardrail={d.guardrail} />
                    ) : (
                      d.review?.verdict === "flag" && <StatusPill status="warn" label="Flagged" />
                    )}
                    {showStatus(d.status) && <DocStatus status={d.status} />}
                  </span>
                </span>
                <span className={clsx("mt-0.5 block text-sm", d.id === selected && "font-medium")}>{d.title}</span>
              </a>
            </li>
          ))}
          {shown.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted">
              {items.length === 0 ? "No reports under out/ yet." : "No report matches."}
            </li>
          )}
        </ul>
      </section>

      <section aria-label="Reader" className={clsx("min-w-0", !selected && "hidden md:block")}>
        {selected && (
          <a
            href={reportHref(null)}
            className="mb-3 inline-flex items-center gap-1 text-sm text-muted md:hidden"
          >
            <ArrowLeft aria-hidden size={16} />
            All reports
          </a>
        )}
        <ReportReader id={selected} />
      </section>
    </div>
  );
};

export default ReportsPage;
