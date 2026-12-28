import type { DeliverableStatus, StageStatus } from "../api/types";
import StatusPill from "./StatusPill";

// Only that the file is intact. A bare "OK" beside a title reads as approval of what it says.
const LOOK: Record<DeliverableStatus, { status: StageStatus; label: string }> = {
  ok: { status: "ok", label: "File intact" },
  broken: { status: "fail", label: "File broken" },
  unchecked: { status: "unknown", label: "File not checked" },
};

const DocStatus = ({ status }: { status: DeliverableStatus }) => <StatusPill {...LOOK[status]} />;

export default DocStatus;
