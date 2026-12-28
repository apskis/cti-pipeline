"""Read the CVE register workbook. Opened read only; never written."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from openpyxl import load_workbook

log = logging.getLogger(__name__)

SHEET = "CVE Register"
HEADER = "CVE / Advisory ID"

# Register header -> API field. The SPL and CQL columns are left out: they are long
# queries for the analyst's own tools, not something the console shows.
COLUMNS = {
    "CVE / Advisory ID": "id",
    "Vendor": "vendor",
    "Product": "product",
    "Vulnerability Type": "vuln_type",
    "CVSS": "cvss",
    "KEV Added": "kev_added",
    "KEV Due": "kev_due",
    "Exploitation Status": "exploitation",
    "GeneLabs Relevance": "relevance",
    "Hunt ID": "hunt_id",
    "Bulletin ID": "bulletin_id",
    "Date Added": "date_added",
    "Remediation Status": "remediation",
    "Observed In Our Logs": "observed",
}
# Exploitation Status is free text ("ITW (CISA KEV)", "PoC public; no known ITW"). A bare
# "exploit" is not enough: "public exploit available" says nothing about attacks.
EXPLOITED = re.compile(
    r"\bITW\b|\bin the wild\b|\bexploited\b|\bexploiting\b|\bexploitation\b|\babused\b|ransomware",
    re.IGNORECASE,
)
SUSPECTED = re.compile(
    r"\b(?:suspected|possible|unconfirmed)\s+(?:ITW|exploitation)\b"
    r"|\b(?:ITW|exploitation)\s+(?:suspected|unconfirmed)\b",
    re.IGNORECASE,
)
# "no confirmed ITW", "None known", "not exploited": the source looked and reports nothing.
NONE_REPORTED = re.compile(
    r"^\s*(?:no|none)\b|\b(?:no|not|never)\s+(?:\w+\s+){0,2}(?:ITW|exploited|exploitation)\b",
    re.IGNORECASE,
)
# A negation covers the rest of its clause, so "not in KEV" is never read as KEV.
NEGATED_CLAUSE = re.compile(r"\b(?:no|not|none|never)\b[^;|()—]*", re.IGNORECASE)
KEV = re.compile(r"\bKEV\b")
# Brackets that belong to the words around them, so they must not end a denial: "not listed in
# Known Exploited Vulnerabilities (KEV)", "not (yet) in KEV". Any other bracket still does.
INLINE_BRACKET = re.compile(
    r"(\bVulnerabilities(?:\s+(?:catalog(?:ue)?|list))?\s*|\bnot\s+)\(([^()]*)\)", re.IGNORECASE
)
# Updates quote the status they replace: 'Active ITW (was "no confirmed ITW" on Dec 14)'.
QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
PIPELINE_ID = re.compile(r"\b(?:CTI|TH)\d{2}-\d{1,4}\b")
SCORE = re.compile(r"^\s*(\d{1,2}(?:\.\d)?)")


@dataclass(frozen=True)
class Cve:
    id: str
    vendor: str
    product: str
    vuln_type: str
    cvss: str
    cvss_score: float | None
    kev_added: str | None
    kev_due: str | None
    exploitation: str
    # confirmed | suspected | none | unknown. "none" means a source reports none, and
    # "unknown" means the register does not say: neither is proof that nobody is attacked.
    exploitation_level: str
    exploited: bool
    relevance: str
    hunt_id: str | None
    bulletin_id: str | None
    date_added: str | None
    remediation: str
    observed: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def latest_register(out_dir: Path) -> Path | None:
    found = sorted(
        out_dir.glob("*/registers/CVE_Register_*.xlsx"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return found[0] if found else None


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _date(value: str) -> str | None:
    m = DATE.match(value)
    return m[0] if m else None


def _ref(value: str) -> str | None:
    """The first bulletin or hunt ID in the cell, or None.

    Most cells hold one ID or "n/a". A few older rows are shifted a column and hold
    other text here, so anything that is not an ID is dropped rather than linked.
    """
    m = PIPELINE_ID.search(value)
    return m[0] if m else None


def _score(cvss: str) -> float | None:
    m = SCORE.match(cvss)
    return float(m[1]) if m and float(m[1]) <= 10 else None


def _segment_level(text: str) -> str:
    if SUSPECTED.search(text):
        return "suspected"
    if NONE_REPORTED.search(text):
        return "none"
    return "confirmed" if EXPLOITED.search(NEGATED_CLAUSE.sub(" ", text)) else "unknown"


def exploitation_level(status: str, kev_added: str | None) -> str:
    """What the register's free text says about attacks.

    CISA lists a CVE in KEV only when it is known to be exploited, so KEV decides on its own.
    Otherwise the newest " | UPDATE" segment that says anything about exploitation wins.
    """
    current = INLINE_BRACKET.sub(r"\1 \2", QUOTED.sub(" ", status))
    if kev_added or KEV.search(NEGATED_CLAUSE.sub(" ", current)):
        return "confirmed"
    levels = [_segment_level(part) for part in current.split("|")]
    return next((level for level in reversed(levels) if level != "unknown"), "unknown")


def _cve(row: dict[str, str]) -> Cve:
    status = row.get("exploitation", "")
    kev_added = _date(row.get("kev_added", ""))
    level = exploitation_level(status, kev_added)
    cvss = row.get("cvss", "")
    return Cve(
        id=row["id"],
        vendor=row.get("vendor", ""),
        product=row.get("product", ""),
        vuln_type=row.get("vuln_type", ""),
        cvss=cvss,
        cvss_score=_score(cvss),
        kev_added=kev_added,
        kev_due=_date(row.get("kev_due", "")),
        exploitation=status,
        exploitation_level=level,
        exploited=level == "confirmed",
        relevance=row.get("relevance", ""),
        hunt_id=_ref(row.get("hunt_id", "")),
        bulletin_id=_ref(row.get("bulletin_id", "")),
        date_added=_date(row.get("date_added", "")),
        remediation=row.get("remediation", ""),
        observed=row.get("observed", ""),
    )


def _rows(path: Path) -> Iterator[tuple[object, ...]] | None:
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except (OSError, ValueError, KeyError) as exc:
        log.warning("cannot open %s: %s", path.name, exc)
        return None
    if SHEET not in book.sheetnames:
        book.close()
        return None
    rows = list(book[SHEET].iter_rows(values_only=True))
    book.close()
    return iter(rows)


def _read(path: Path) -> list[Cve] | None:
    """Every CVE row under the header; None when the sheet or header is missing."""
    rows = _rows(path)
    if rows is None:
        return None
    for row in rows:
        if _text(row[0] if row else None) == HEADER:
            fields = [COLUMNS.get(_text(cell)) for cell in row]
            break
    else:
        return None
    found: list[Cve] = []
    for row in rows:
        first = _text(row[0] if row else None)
        # the real workbook repeats its header row further down; it is not a CVE
        if first in ("", HEADER):
            continue
        values = {f: _text(v) for f, v in zip(fields, row, strict=False) if f}
        found.append(_cve(values))
    return found


# Reading the workbook takes about a second; keep it per file and modification time.
_CACHE: dict[tuple[str, int], list[Cve] | None] = {}


def read_register(path: Path) -> list[Cve] | None:
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _CACHE:
        _CACHE[key] = _read(path)
    return _CACHE[key]


def count_cves(path: Path) -> int | None:
    cves = read_register(path)
    return None if cves is None else len(cves)
