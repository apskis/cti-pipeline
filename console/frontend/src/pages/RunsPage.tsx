import clsx from "clsx";
import { ArrowLeft, CircleAlert } from "lucide-react";
import { useMemo, useState } from "react";

import { useRuns } from "../api/client";
import LoadState from "../components/LoadState";
import RunDetail from "../components/RunDetail";
import StatusPill from "../components/StatusPill";
import { joinAgents, runAgents } from "../lib/agents";
import { componentLabel } from "../lib/components";
import { formatMoney, formatWhen } from "../lib/format";
import { runHref } from "../lib/route";

const chipClass = (on: boolean) =>
  clsx(
    "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs",
    on
      ? "border-accent/60 bg-accent-soft font-medium text-accent-soft-ink"
      : "border-line text-muted hover:bg-raised hover:text-ink",
  );

const RunsPage = ({ selected }: { selected: string | null }) => {
  const runs = useRuns();
  const [component, setComponent] = useState("all");
  const [failedOnly, setFailedOnly] = useState(false);

  const items = runs.data;
  // Components in the order they first appear, newest run first, so the busiest leads.
  const counts = useMemo(() => {
    const byComponent = new Map<string, number>();
    for (const r of items ?? []) byComponent.set(r.component, (byComponent.get(r.component) ?? 0) + 1);
    return byComponent;
  }, [items]);
  const failed = useMemo(() => (items ?? []).filter((r) => !r.ok).length, [items]);
  const shown = useMemo(
    () =>
      (items ?? []).filter(
        (r) => (component === "all" || r.component === component) && (!failedOnly || !r.ok),
      ),
    [items, component, failedOnly],
  );

  if (!items) {
    return <LoadState error={runs.error} onRetry={() => void runs.refetch()} />;
  }

  return (
    <div className="grid gap-6 md:grid-cols-[21rem_minmax(0,1fr)]">
      {/* On a phone the list and the detail take turns; side by side from tablet width. */}
      <section
        aria-label="Runs"
        className={clsx("self-start rounded-xl border border-line bg-surface", selected && "hidden md:block")}
      >
        <div className="flex flex-col gap-3 border-b border-line p-4">
          <div>
            <h3 className="font-semibold">History</h3>
            <p className="font-mono text-xs text-faint" aria-live="polite">
              {shown.length === items.length
                ? `${items.length} runs, newest first`
                : `${shown.length} of ${items.length} runs, newest first`}
            </p>
          </div>
          {counts.size > 1 && (
            <div role="group" aria-label="Component" className="flex flex-wrap gap-1.5">
              {[...counts.keys(), "all"].map((c) => (
                <button
                  key={c}
                  type="button"
                  aria-pressed={component === c}
                  onClick={() => setComponent(c)}
                  className={chipClass(component === c)}
                >
                  {c === "all" ? "All" : componentLabel(c)}
                  <span className="font-mono text-faint">{c === "all" ? items.length : counts.get(c)}</span>
                </button>
              ))}
            </div>
          )}
          {failed > 0 && (
            <button
              type="button"
              aria-pressed={failedOnly}
              onClick={() => setFailedOnly(!failedOnly)}
              className={clsx(chipClass(failedOnly), "self-start")}
            >
              <CircleAlert aria-hidden size={13} className="text-fail-ink" />
              Failed only
              <span className="font-mono text-faint">{failed}</span>
            </button>
          )}
        </div>
        <ul className="max-h-[70vh] overflow-y-auto">
          {shown.map((r) => (
            <li key={r.id} className="border-b border-line last:border-b-0">
              <a
                href={runHref(r.id)}
                aria-current={r.id === selected ? "page" : undefined}
                className={clsx(
                  "block border-l-[3px] px-3 py-2.5 hover:bg-raised",
                  r.id === selected ? "border-accent bg-accent-soft" : "border-transparent",
                )}
              >
                <span className="flex items-center justify-between gap-2 text-xs text-faint">
                  <span className="font-mono">{formatWhen(r.started)}</span>
                  {!r.ok && <StatusPill status="fail" label="Failed" />}
                </span>
                <span className="mt-0.5 flex items-baseline justify-between gap-2 text-sm">
                  <span className={clsx(r.id === selected && "font-medium")}>
                    {componentLabel(r.component)}
                    {r.kind !== "scan" && (
                      <span className="ml-1.5 rounded border border-line px-1 text-xs text-muted">rebuild</span>
                    )}
                  </span>
                  <span className="font-mono text-xs text-muted">{formatMoney(r.cost_usd)}</span>
                </span>
                <span className="mt-0.5 block text-xs text-faint first-letter:uppercase">
                  {joinAgents(runAgents(r.component, r.sessions.map((s) => s.label)))}
                </span>
              </a>
            </li>
          ))}
          {shown.length === 0 && (
            <li className="px-3 py-6 text-center text-sm text-muted">
              {items.length === 0 ? "No runs in the cost logs yet." : "No run matches."}
            </li>
          )}
        </ul>
      </section>

      <section aria-label="Run detail" className={clsx("min-w-0", !selected && "hidden md:block")}>
        {selected && (
          <a href={runHref(null)} className="mb-3 inline-flex items-center gap-1 text-sm text-muted md:hidden">
            <ArrowLeft aria-hidden size={16} />
            All runs
          </a>
        )}
        <RunDetail id={selected} />
      </section>
    </div>
  );
};

export default RunsPage;
