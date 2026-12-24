#!/usr/bin/env python3
"""Compare, in code, what a hunt report says with what its reviewer found in the logs.

A reviewer once passed a sentence naming two hosts while its own notes named three. It had
reworded the sentence and then agreed with the rewording. So each claim now quotes the
report and gives both sets of values, and this script does the comparing. It also finds the
addresses and clock times in the report that no claim compared.

It cannot tell whether the reviewer read the logs correctly. It only stops a review from
contradicting itself, or from skipping a value without saying so.

    python3 scripts/claim_check.py <review.json> <report>

Exit 0 when the claim list is sound, 1 when it is not, 2 when a file cannot be read.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core" / "tools"))

import analytic_lint  # noqa: E402

# Kinds whose two value lists are compared. "other" is for claims that are not a list of
# values, such as a verdict or something that did not happen.
SET_KINDS = frozenset({"hosts", "users", "processes", "addresses", "count"})
KINDS = SET_KINDS | {"time", "order", "other"}
ADDRESS = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
CLOCK = re.compile(r"(?<![\d:])\d{2}:\d{2}(?::\d{2})?(?![\d:])")
# The report's own start and finish stamps, and a window that begins at midnight. No log
# event can confirm these.
RUN_STAMP = re.compile(r"\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?(?: UTC)?\s*")
MIDNIGHT = "00:00"
STAMPED = re.compile(r"((?:\d{4}-\d{2}-\d{2}[ T])?\d{2}:\d{2}(?::\d{2})?)\s+(.+)")


def _plain(text: str) -> str:
    """Letters and digits only, so spacing and citation marks cannot hide a match."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _values(claim: dict[str, Any], side: str) -> list[str]:
    raw = claim.get(side)
    return [str(v).strip() for v in raw if str(v).strip()] if isinstance(raw, list) else []


def _normal(kind: str, value: str) -> str:
    value = value.lower()
    if kind == "hosts" and not ADDRESS.fullmatch(value):
        return value.split(".")[0]  # FYODOR-L and FYODOR-L.froth.ly are one host
    return value.replace(",", "") if kind == "count" else value


def _first_seen(stamped: list[str]) -> list[str] | None:
    """Labels in the order the logs show them, or None when an entry has no time."""
    matches = [STAMPED.fullmatch(s) for s in stamped]
    if not all(matches):
        return None
    ordered = sorted((m[1].replace("T", " "), m[2].lower()) for m in matches if m)
    return list(dict.fromkeys(label for _, label in ordered))


def _values_agree(kind: str, said: list[str], found: list[str]) -> bool:
    if kind == "order":
        return _first_seen(found) == [v.lower() for v in said]
    if kind == "time":
        # A report may give minutes where the log has seconds.
        clocks = [c for v in found for c in CLOCK.findall(v)]
        return all(any(c.startswith(t) for c in clocks) for v in said for t in CLOCK.findall(v))
    return {_normal(kind, v) for v in said} == {_normal(kind, v) for v in found}


def _claim_problem(claim: dict[str, Any], document: str) -> str | None:
    quote = str(claim.get("quote", ""))
    label = quote[:100] or "a claim with no quote"
    kind, result = claim.get("kind"), claim.get("result")
    if result not in ("holds", "wrong"):
        return f"Not checked against the logs: {label}"
    if not _plain(quote) or _plain(quote) not in document:
        return f"Not a quote from the report: {label}"
    if kind not in KINDS:
        return f"No valid kind given: {label}"
    if kind == "other":
        return None
    said, found = _values(claim, "report"), _values(claim, "logs")
    if not said or (not found and result == "holds"):
        return f"Values missing, so nothing was compared: {label}"
    if kind not in ("count", "order"):  # a count may be a word; order uses short labels
        for value in said:
            if _plain(value) not in _plain(quote):
                return f"The quote does not say {value}: {label}"
    if result == "holds" and not _values_agree(str(kind), said, found):
        return (f"Marked as holding, but the report says {', '.join(said)} "
                f"and the logs say {', '.join(found)}: {label}")
    return None


def _uncompared(blocks: list[str], claims: list[dict[str, Any]]) -> list[str]:
    """Addresses and clock times in the report's own words that no claim compared."""
    # A search is not a claim.
    prose = "\n".join(b for b in blocks if "index=" not in b and not RUN_STAMP.fullmatch(b))
    problems = []
    for kind, pattern in (("addresses", ADDRESS), ("time", CLOCK)):
        compared = {m for c in claims if c.get("kind") == kind
                    for v in _values(c, "report") for m in pattern.findall(v)}
        missing = sorted(set(pattern.findall(prose)) - compared - {MIDNIGHT})
        if missing:
            problems.append(f"In the report but in no {kind} claim: {', '.join(missing)}")
    return problems


def claim_problems(review: dict[str, Any], blocks: list[str]) -> list[str]:
    """Why this review's claim list cannot be trusted; empty when it can."""
    rows = review.get("claims")
    claims = [c for c in rows if isinstance(c, dict)] if isinstance(rows, list) else []
    if not claims:
        return ["The reviewer did not list the claims it checked against the logs."]
    document = _plain(" ".join(blocks))
    problems = [p for c in claims if (p := _claim_problem(c, document))]
    if any(c.get("result") == "wrong" for c in claims) and not review.get("findings"):
        problems.append("The reviewer marked a claim wrong but wrote no finding for it.")
    return problems + _uncompared(blocks, claims)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        review = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        blocks = analytic_lint.read_blocks(Path(argv[1]))
    except (OSError, ValueError) as exc:
        print(f"cannot read: {exc}")
        return 2
    problems = claim_problems(review, blocks)
    print("\n".join(problems) or f"{len(review['claims'])} claims, all compared")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
