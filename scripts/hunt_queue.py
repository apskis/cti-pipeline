#!/usr/bin/env python3
"""Choose the hunt packages for one threat-hunting run and write the run's brief.

    python3 scripts/hunt_queue.py        # writes state/_work/hunt-brief.json under OUTPUT_DIR

Which package is next, whether it was already hunted, and what window applies are rules, not
judgement, so they are settled here and the hunting session reads the answer. The brief is
JSON: the dataset, the window, where reports go, and one entry per selected hunt with a plain
text copy of its package beside the brief.

Environment:
  HUNT_PACKAGES_DIR  folder of hunt packages (default: hunt_packages in config/paths.json).
                     Packages this component wrote itself, for pivot hunts, are always included
  HUNT_ID            hunt only this one, e.g. TH26-41
  HUNT_LIMIT         most hunts in one run (default 1)
  HUNT_DATASET       empty for live telemetry over the last 14 days, or botsv3 for the demo data

Exit codes: 0 something to hunt, 2 a bad setting, 3 nothing to hunt.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from resolve_paths import CONFIG, expand

WINDOW_DAYS = 14
MAX_LIMIT = 12
NOTHING_TO_HUNT = 3
DEMO_PREFIX = "demo-"
# TH26-41, the older TH-26-41, TH2641 as older report names have it, and pivots (TH26-41A).
HUNT_ID = re.compile(r"(?<![A-Za-z0-9])TH-?(\d{2})-?(\d{2,})([A-Z]?)(?![A-Za-z0-9])")


class QueueError(Exception):
    """A setting cannot be used; the message says which."""


@dataclass(frozen=True)
class Dataset:
    """A fixed demo dataset: its own index and the day its events fall on."""

    index: str
    start: dt.datetime
    end: dt.datetime
    notice: str


DATASETS: dict[str, Dataset] = {
    "botsv3": Dataset(
        index="botsv3",
        start=dt.datetime(2018, 8, 20, tzinfo=dt.UTC),
        end=dt.datetime(2018, 8, 21, tzinfo=dt.UTC),
        notice=(
            "DEMONSTRATION DATA. This hunt ran against Splunk's public BOTS v3 dataset "
            "(a fictional company, 20 August 2018), not {company} telemetry. Nothing here "
            "describes {company}'s systems, users or exposure."
        ),
    ),
}


@dataclass(frozen=True)
class Package:
    """One hunt package on disk."""

    hunt_id: str
    path: Path

    @property
    def order(self) -> tuple[int, int, str]:
        year, number, letter = HUNT_ID.fullmatch(self.hunt_id).groups()  # type: ignore[union-attr]
        return int(year), int(number), letter


def hunt_id_in(name: str) -> str | None:
    """The hunt ID in a file name or setting, in the THYY-NN form, or None."""
    match = HUNT_ID.search(name.replace("_", " "))
    return f"TH{match.group(1)}-{match.group(2)}{match.group(3)}" if match else None


def _documents(folder: Path) -> Iterator[Path]:
    # Word leaves ~$name.docx lock files beside an open document.
    return (p for p in sorted(folder.rglob("*.docx")) if not p.name.startswith("~$"))


def find_packages(folders: list[Path]) -> dict[str, Package]:
    """Hunt packages by ID. The first folder that has an ID wins."""
    found: dict[str, Package] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in _documents(folder):
            hunt_id = hunt_id_in(path.name)
            if hunt_id and "complete" not in path.stem.lower():
                found.setdefault(hunt_id, Package(hunt_id, path))
    return found


def completed_ids(archive: Path) -> set[str]:
    """Hunts that already have a finished report in this archive.

    Demo folders sit inside the live archive, so their reports are left out unless the
    archive asked about is itself a demo folder.
    """
    if not archive.is_dir():
        return set()
    names = (p.stem for p in _documents(archive)
             if "complete" in p.stem.lower()
             and not p.relative_to(archive).parts[0].startswith(DEMO_PREFIX))
    return {hunt_id for name in names if (hunt_id := hunt_id_in(name))}


def select(packages: dict[str, Package], done: set[str], wanted: str, limit: int) -> list[Package]:
    """The hunts to run: the one asked for, or the newest that have no report yet."""
    if wanted:
        hunt_id = hunt_id_in(wanted.upper())
        if hunt_id is None:
            raise QueueError("HUNT_ID is not a hunt ID like TH26-41")
        if hunt_id not in packages:
            raise QueueError(f"no package for {hunt_id}")
        if hunt_id in done:
            raise QueueError(f"{hunt_id} already has a finished report; move it away to hunt again")
        return [packages[hunt_id]]
    waiting = [p for hunt_id, p in packages.items() if hunt_id not in done]
    return sorted(waiting, key=lambda p: p.order, reverse=True)[:limit]


def package_text(path: Path) -> str:
    """Paragraphs and table rows of a package in reading order."""
    from docx import Document
    from docx.table import Table

    lines: list[str] = []
    for block in Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            lines += [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
        elif block.text.strip():
            lines.append(block.text)
    return "\n".join(lines) + "\n"


def _limit(env: Mapping[str, str]) -> int:
    raw = env.get("HUNT_LIMIT", "").strip() or "1"
    if not raw.isdecimal() or not 1 <= int(raw) <= MAX_LIMIT:
        raise QueueError(f"HUNT_LIMIT must be a whole number from 1 to {MAX_LIMIT}")
    return int(raw)


def _dataset(env: Mapping[str, str]) -> tuple[str, Dataset | None]:
    name = env.get("HUNT_DATASET", "").strip().lower()
    if name and name not in DATASETS:
        raise QueueError(f"HUNT_DATASET must be empty or one of: {', '.join(DATASETS)}")
    return name, DATASETS.get(name)


def _window(start: dt.datetime, end: dt.datetime) -> dict[str, str | int]:
    # Epoch seconds as well: Splunk reads them the same way whatever time zone its user has.
    return {
        "start_utc": f"{start:%Y-%m-%d %H:%M} UTC",
        "end_utc": f"{end:%Y-%m-%d %H:%M} UTC",
        "earliest": int(start.timestamp()),
        "latest": int(end.timestamp()),
    }


def build_brief(env: Mapping[str, str], now: dt.datetime, work: Path) -> dict[str, object]:
    """Select the hunts, copy their text into ``work`` and return the run's brief."""
    paths = json.loads(CONFIG.read_text(encoding="utf-8"))
    own_packages = expand(paths["hunt_packages"])
    archive = expand(paths["hunt_archive"])
    mounted = env.get("HUNT_PACKAGES_DIR", "").strip()
    name, dataset = _dataset(env)
    limit = _limit(env)
    # Demo reports sit in their own folder, so hunting a package on demo data never marks it
    # as hunted on live telemetry, and nobody files the two together.
    if dataset:
        archive = archive / f"{DEMO_PREFIX}{name}"
        window = _window(dataset.start, dataset.end)
    else:
        window = _window(now - dt.timedelta(days=WINDOW_DAYS), now)

    folders = [Path(mounted)] if mounted else []
    packages = find_packages([*folders, own_packages])
    chosen = select(packages, completed_ids(archive), env.get("HUNT_ID", ""), limit)
    work.mkdir(parents=True, exist_ok=True)
    hunts = []
    for package in chosen:
        text = work / f"{package.hunt_id}-package.txt"
        text.write_text(package_text(package.path), encoding="utf-8")
        hunts.append({"id": package.hunt_id, "package": str(package.path), "text": str(text)})
    return {
        "dataset": name or "live",
        "demo": dataset is not None,
        "notice": dataset.notice.format(company=_company_name()) if dataset else "",
        "index": dataset.index if dataset else "",
        "window": window,
        "reports_dir": str(archive),
        "pivot_packages_dir": str(own_packages),
        "packages_found": len(packages),
        "hunt_limit": limit,
        "hunts": hunts,
    }


def _company_name() -> str:
    sys.path.insert(0, str(CONFIG.parent.parent / "core" / "tools"))
    from cti_profile import load_company

    return load_company().brand.name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=expand("${OUTPUT_DIR}/state/_work/hunt-brief.json"))
    args = parser.parse_args(argv)
    # A brief left by an earlier run must never be mistaken for this one's.
    args.out.unlink(missing_ok=True)
    try:
        brief = build_brief(os.environ, dt.datetime.now(dt.UTC), args.out.parent)
    except QueueError as exc:
        print(f"[hunt] {exc}", file=sys.stderr)
        return 2
    args.out.write_text(json.dumps(brief, indent=2) + "\n", encoding="utf-8")
    Path(str(brief["reports_dir"])).mkdir(parents=True, exist_ok=True)
    ids = [hunt["id"] for hunt in brief["hunts"]]  # type: ignore[union-attr]
    print(f"[hunt] dataset={brief['dataset']} packages={brief['packages_found']} "
          f"selected={ids or 'none'} -> {args.out}")
    return 0 if ids else NOTHING_TO_HUNT


if __name__ == "__main__":
    raise SystemExit(main())
