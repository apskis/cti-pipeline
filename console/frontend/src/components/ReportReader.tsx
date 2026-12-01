import { Download, FileText, LoaderCircle } from "lucide-react";
import { useMemo, useState } from "react";

import { fileUrl, pdfUrl, useDeliverableDocument, usePdfReady } from "../api/client";
import type { DeliverableDocument } from "../api/types";
import { REVIEWER, kindAgents } from "../lib/agents";
import { formatDay } from "../lib/format";
import { CHECKED_KINDS, STATUS_VIEW } from "../lib/guardrails";
import { kindLabel } from "../lib/kinds";
import { sanitizeReport } from "../lib/sanitize";
import DocStatus from "./DocStatus";
import GuardrailPanel from "./Guardrail";
import IntendedFor, { IntendedSummary } from "./IntendedFor";
import ReviewNote, { REVIEWED_KINDS } from "./ReviewNote";
import StatusPill from "./StatusPill";

type View = "branded" | "text";

const LINK_BUTTON =
  "inline-flex shrink-0 items-center gap-1.5 rounded-md border border-line px-3 py-1.5 text-sm hover:bg-raised";

/** The report exactly as Word lays it out, made into a PDF by the backend and framed. */
const BrandedPdf = ({ id, onShowText }: { id: string; onShowText: () => void }) => {
  const ready = usePdfReady(id, true);

  if (ready.error) {
    return (
      <div className="py-16 text-center text-muted" role="alert">
        <p>Could not make the branded PDF. {ready.error.message}</p>
        <button type="button" onClick={onShowText} className={`${LINK_BUTTON} mt-4`}>
          Show the text view
        </button>
      </div>
    );
  }
  if (!ready.data) {
    return (
      <div className="flex flex-col items-center gap-2 py-16 text-center text-muted" role="status">
        <LoaderCircle aria-hidden size={20} className="animate-spin motion-reduce:animate-none" />
        <p>Making the branded PDF with Word.</p>
        <p className="text-xs">
          This takes a second or two, but up to a minute when Word has just started: after the
          console starts or after hours without a PDF.
        </p>
        <button type="button" onClick={onShowText} className={`${LINK_BUTTON} mt-2`}>
          Read the text instead
        </button>
      </div>
    );
  }
  return (
    <iframe
      title={`${id}, branded PDF`}
      src={`${pdfUrl(id)}#view=FitH`}
      className="h-[80vh] w-full rounded-md border border-line bg-white"
    />
  );
};

const PRIMARY_BUTTON =
  "inline-flex shrink-0 items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover";

// Routing lives in the URL hash, so an in page #anchor would navigate away. Scroll instead.
const scrollToId = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

interface TileProps {
  label: string;
  children: React.ReactNode;
  /** The id of the detail further down that the tile's button scrolls to. None: no button. */
  target?: string;
  action?: string;
}

const Tile = ({ label, children, target, action }: TileProps) => (
  <div className="flex items-start justify-between gap-2 rounded-xl border border-line bg-surface p-3 text-sm">
    <div className="min-w-0">
      <p className="text-xs text-muted">{label}</p>
      <div className="mt-1 flex flex-wrap items-center gap-2 font-medium">{children}</div>
    </div>
    {target && action && (
      <button
        type="button"
        onClick={() => scrollToId(target)}
        className="shrink-0 text-xs text-accent underline underline-offset-2 hover:text-ink"
      >
        {action}
      </button>
    )}
  </div>
);

/**
 * Three tiles that answer, before any reading: did the AI clear it, did the Reviewer, and
 * who is it for. Each links down to its detail. Only the checks this kind goes through show.
 */
const SummaryStrip = ({ doc }: { doc: DeliverableDocument }) => {
  const checked = CHECKED_KINDS.has(doc.kind);
  const reviewed = REVIEWED_KINDS.has(doc.kind);
  const view = doc.guardrail ? STATUS_VIEW[doc.guardrail.status] : null;
  const review = doc.review;
  return (
    <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {checked && (
        <Tile
          label="AI self check"
          target={doc.guardrail ? "self-check" : undefined}
          action={doc.guardrail ? "Details" : undefined}
        >
          {view ? <StatusPill status={view.pill} label={view.label} /> : <StatusPill status="unknown" label="Not run yet" />}
        </Tile>
      )}
      {reviewed && (
        <Tile label={`The ${REVIEWER}`} target="reviewer-notes" action="Show notes">
          {review ? (
            <>
              <StatusPill status={review.verdict === "flag" ? "warn" : "ok"} label={review.verdict === "flag" ? "Flagged" : "Verified"} />
              {review.checked_at && <span className="font-mono text-xs text-muted">{formatDay(review.checked_at.slice(0, 10))}</span>}
            </>
          ) : (
            <StatusPill status="unknown" label="Not checked yet" />
          )}
        </Tile>
      )}
      <Tile label="Intended for" target="intended-for" action="See who">
        <IntendedSummary reportId={doc.id} kind={doc.kind} />
      </Tile>
    </div>
  );
};

/** The reader's card while there is no document to show yet. */
const Placeholder = ({ children, role }: { children: React.ReactNode; role?: "alert" | "status" }) => (
  <p role={role} className="rounded-xl border border-line bg-surface px-4 py-16 text-center text-muted">
    {children}
  </p>
);

/** One deliverable: its branded PDF or a text rendering, with downloads of both files. */
const ReportReader = ({ id }: { id: string | null }) => {
  const doc = useDeliverableDocument(id);
  const html = useMemo(() => (doc.data ? sanitizeReport(doc.data.html) : ""), [doc.data]);
  // Remembered per report, so moving to another report starts on its branded view again.
  const [chosen, setChosen] = useState<{ id: string | null; view: View }>({ id, view: "branded" });
  const picked: View = chosen.id === id ? chosen.view : "branded";

  if (id === null) {
    return <Placeholder>Pick a report from the list to read it here.</Placeholder>;
  }
  if (doc.error) {
    return (
      <Placeholder role="alert">
        Could not open {id}. {doc.error.message}
      </Placeholder>
    );
  }
  if (!doc.data) {
    return <Placeholder role="status">Opening {id}.</Placeholder>;
  }

  const d = doc.data;
  const view: View = d.pdf ? picked : "text";
  const show = (next: View) => setChosen({ id, view: next });
  // A document the AI could not clear is the one thing to act on, so its reasons stay above
  // the document. Anything else is settled, and its detail waits below the document.
  const needsYou = d.guardrail?.status === "needs-human";
  const details = (
    <>
      {/* With no record yet the tile above already says so; nothing to repeat here. */}
      {d.guardrail && !needsYou && (
        <div id="self-check" className="scroll-mt-4">
          <GuardrailPanel kind={d.kind} guardrail={d.guardrail} />
        </div>
      )}
      {/* The self check panel already gives the decision; the Reviewer's own notes stay
          one click away instead of repeating the same findings underneath it. */}
      <div id="reviewer-notes" className="scroll-mt-4">
        {d.guardrail && d.review ? (
          <details className="mb-4 text-sm">
            <summary className="cursor-pointer text-muted">The {REVIEWER}'s full notes</summary>
            <div className="mt-2">
              <ReviewNote kind={d.kind} review={d.review} />
            </div>
          </details>
        ) : (
          <ReviewNote kind={d.kind} review={d.review} />
        )}
      </div>
    </>
  );
  return (
    <article aria-labelledby="reader-title">
      <header className="rounded-xl border border-line bg-surface p-4 md:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="font-mono text-xs text-faint">
              {kindLabel(d.kind)} / {d.id}
            </p>
            <h2 id="reader-title" className="mt-1 text-xl font-semibold tracking-tight">
              {d.title}
            </h2>
            <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.8125rem] text-muted">
              <span>
                First seen <span className="font-mono text-ink">{formatDay(d.first_seen)}</span>
              </span>
              <span>{kindAgents(d.kind)}</span>
              <DocStatus status={d.status} />
            </p>
            {d.problem && <p className="mt-2 text-sm text-fail-ink">{d.problem}</p>}
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            {d.pdf && (
              <a href={pdfUrl(d.id, true)} download className={PRIMARY_BUTTON}>
                <Download aria-hidden size={16} />
                Download .pdf
              </a>
            )}
            <a href={fileUrl(d.id)} download className={d.pdf ? LINK_BUTTON : PRIMARY_BUTTON}>
              <FileText aria-hidden size={16} />
              Download .docx
            </a>
          </div>
        </div>
      </header>

      <SummaryStrip doc={d} />

      {needsYou && (
        <div id="self-check" className="mt-4 scroll-mt-4">
          <GuardrailPanel kind={d.kind} guardrail={d.guardrail} />
        </div>
      )}

      <section aria-label="Document" className="mt-4 rounded-xl border border-line bg-surface p-3 md:p-4">
        {d.pdf && (
          <div
            role="group"
            aria-label="How to show the report"
            className="mb-3 inline-flex rounded-md border border-line bg-page p-0.5 text-sm"
          >
            {(
              [
                ["branded", "Branded"],
                ["text", "Text"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={view === value}
                onClick={() => show(value)}
                className={`rounded px-3 py-1 ${view === value ? "bg-accent-soft font-medium text-accent-soft-ink" : "text-muted hover:text-ink"}`}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {view === "branded" ? (
          <BrandedPdf id={d.id} onShowText={() => show("text")} />
        ) : (
          /* Safe to inject: sanitizeReport keeps plain document markup only. */
          <div className="report px-1 md:px-3" dangerouslySetInnerHTML={{ __html: html }} />
        )}
      </section>

      <div className="mt-4">{details}</div>
      <IntendedFor reportId={d.id} kind={d.kind} />
    </article>
  );
};

export default ReportReader;
