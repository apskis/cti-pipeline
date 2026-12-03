import clsx from "clsx";
import { FileText } from "lucide-react";
import { useMemo } from "react";

import { useRunDetail } from "../api/client";
import type { RunDetail as RunDetailData } from "../api/types";
import { joinAgents, runAgents, sessionName } from "../lib/agents";
import { componentLabel } from "../lib/components";
import { formatCount, formatDuration, formatMoney, formatWhen } from "../lib/format";
import { reportHref } from "../lib/route";
import { sanitizeReport } from "../lib/sanitize";
import PipelineFlow, { StatusTally } from "./PipelineFlow";
import StatusPill from "./StatusPill";
import { Card, PRIMARY_BUTTON, Placeholder, Tile, scrollToId } from "./ui";

const Sessions = ({ run }: { run: RunDetailData }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-sm">
      <thead className="border-b border-line text-left text-xs text-muted">
        <tr>
          <th className="px-3 py-2 font-medium">Agent</th>
          <th className="px-3 py-2 font-medium">Started</th>
          <th className="px-3 py-2 text-right font-medium">Time</th>
          <th className="px-3 py-2 text-right font-medium">Turns</th>
          <th className="px-3 py-2 text-right font-medium">Cost</th>
          <th className="px-3 py-2 font-medium">Result</th>
        </tr>
      </thead>
      <tbody>
        {run.sessions.map((s) => (
          // A failed session is tinted so it stands out in a long run without reading every pill.
          <tr key={`${s.label}-${s.started}`} className={clsx("border-t border-line", !s.ok && "bg-fail-bg/60")}>
            <td className="px-3 py-2" title={s.label}>
              {sessionName(run.component, s.label)}
            </td>
            <td className="whitespace-nowrap px-3 py-2 font-mono text-xs text-muted">{formatWhen(s.started)}</td>
            <td className="px-3 py-2 text-right font-mono text-xs">{formatDuration(s.duration_s)}</td>
            <td className="px-3 py-2 text-right font-mono text-xs">{s.turns}</td>
            <td className="px-3 py-2 text-right font-mono text-xs">{formatMoney(s.cost_usd)}</td>
            <td className="px-3 py-2">
              <StatusPill status={s.ok ? "ok" : "fail"} label={s.ok ? "OK" : "Failed"} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

const Written = ({ run }: { run: RunDetailData }) => {
  if (run.written.length === 0) {
    return (
      <p className="text-sm text-muted">
        No document still carries this run's save time. A later rebuild may have saved them again.
      </p>
    );
  }
  return (
    <ul className="grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2">
      {run.written.map((d) => (
        <li key={d.id} className="min-w-0 truncate">
          <a href={reportHref(d.id)} className="font-mono text-xs text-accent underline underline-offset-2 hover:text-ink">
            {d.id}
          </a>{" "}
          <span>{d.title}</span>
        </li>
      ))}
    </ul>
  );
};

/** One run: who ran, how long, what it cost, the stages, what it wrote and its report. */
const RunDetail = ({ id }: { id: string | null }) => {
  const detail = useRunDetail(id);
  const report = detail.data?.report;
  const html = useMemo(() => (report ? sanitizeReport(report.html) : ""), [report]);

  if (id === null) {
    return <Placeholder>Pick a run from the list to see it here.</Placeholder>;
  }
  if (detail.error) {
    return <Placeholder role="alert">Could not open that run. {detail.error.message}</Placeholder>;
  }
  if (!detail.data) {
    return <Placeholder role="status">Opening the run.</Placeholder>;
  }

  const run = detail.data;
  const agents = runAgents(run.component, run.sessions.map((s) => s.label));
  return (
    <article aria-labelledby="run-title">
      <header className="rounded-xl border border-line bg-surface p-4 md:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="font-mono text-xs text-faint">
              {componentLabel(run.component)} / {run.kind === "scan" ? "Scan run" : "Rebuild only"}
              {run.mode && ` / ${run.mode}`}
            </p>
            <h2 id="run-title" className="mt-1 text-xl font-semibold text-brand">
              {formatWhen(run.started)}
            </h2>
            <div className="mt-2">
              <StatusPill
                status={run.ok ? "ok" : "fail"}
                label={run.ok ? "All sessions OK" : "A session failed"}
              />
            </div>
          </div>
          {report && (
            <button type="button" onClick={() => scrollToId("run-report")} className={PRIMARY_BUTTON}>
              <FileText aria-hidden size={16} />
              Open the run report
            </button>
          )}
        </div>
      </header>

      <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Tile label="Sessions">
          <span className="text-lg">{formatCount(run.sessions.length)}</span>
          <span className="text-xs font-normal text-faint">
            by {agents.length === 1 ? "1 agent" : `${agents.length} agents`}
          </span>
        </Tile>
        <Tile label="Model time">
          <span className="font-mono text-lg">{formatDuration(run.duration_s)}</span>
        </Tile>
        <Tile label="Cost">
          <span className="font-mono text-lg">{formatMoney(run.cost_usd)}</span>
          <span className="text-xs font-normal text-faint">at API prices</span>
        </Tile>
        <Tile
          label="Documents saved"
          target={run.written.length > 0 ? "run-documents" : undefined}
          action={run.written.length > 0 ? "See them" : undefined}
        >
          <span className="text-lg">{formatCount(run.written.length)}</span>
        </Tile>
      </div>

      {run.stages.length > 0 && (
        <Card title="Stages" aside={<StatusTally stages={run.stages} />}>
          <PipelineFlow stages={run.stages} row={false} />
        </Card>
      )}

      <Card title="Sessions" aside={<p className="text-xs text-faint first-letter:uppercase">{joinAgents(agents)}</p>}>
        <Sessions run={run} />
      </Card>

      <Card title="Documents saved during this run" id="run-documents">
        <Written run={run} />
      </Card>

      <Card title={report ? `Run report, ${report.name}` : "Run report"} id="run-report">
        {report ? (
          /* Safe to inject: sanitizeReport keeps plain document markup only. */
          <div className="report" dangerouslySetInnerHTML={{ __html: html }} />
        ) : (
          <p className="text-sm text-muted">
            {run.kind === "scan"
              ? `${componentLabel(run.component)} leaves no run report the console can find.`
              : "A rebuild writes documents, not a run report."}
          </p>
        )}
      </Card>
    </article>
  );
};

export default RunDetail;
