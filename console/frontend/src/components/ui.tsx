import clsx from "clsx";

/** Pieces the Reports and Runs pages share, so both keep one look. */

export const PRIMARY_BUTTON =
  "inline-flex shrink-0 items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover";

export const LINK_BUTTON =
  "inline-flex shrink-0 items-center gap-1.5 rounded-md border border-line px-3 py-1.5 text-sm hover:bg-raised";

// Routing lives in the URL hash, so an in page #anchor would navigate away. Scroll instead.
export const scrollToId = (id: string) =>
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

interface TileProps {
  label: string;
  children: React.ReactNode;
  /** The id of the detail further down that the tile's button scrolls to. None: no button. */
  target?: string;
  action?: string;
}

export const Tile = ({ label, children, target, action }: TileProps) => (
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

/** The empty, loading and error states, in a card so the column never looks bare. */
export const Placeholder = ({ children, role }: { children: React.ReactNode; role?: "alert" | "status" }) => (
  <p role={role} className="rounded-xl border border-line bg-surface px-4 py-16 text-center text-muted">
    {children}
  </p>
);

interface CardProps {
  title: string;
  /** Lets a tile scroll here. */
  id?: string;
  /** Sits at the top right of the card, beside the title. */
  aside?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

/** A titled card that is also a named region, so screen readers can jump between them. */
export const Card = ({ title, id, aside, children, className }: CardProps) => (
  <section
    id={id}
    aria-label={title}
    className={clsx("mt-4 scroll-mt-4 rounded-xl border border-line bg-surface p-4", className)}
  >
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <h3 className="font-semibold">{title}</h3>
      {aside}
    </div>
    {children}
  </section>
);
