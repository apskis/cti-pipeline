#!/usr/bin/env python3
"""Check a hunt report's facts with someone who has not seen the report.

A reviewer who reads a sentence and then the logs tends to agree with the sentence. Three
trials cleared a report whose errors the reviewer's own searches contradicted. So one
session turns the report into questions, a second answers them from Splunk without knowing
what the report says, and this script compares the two.

    pending --list L --since T --out P    list the reports this run has not checked yet
    questions <questions.json> <report>   the question writer checks its own list
    prepare --list L --dir D              strip the report's answers, write D/<id>/questions.json
    compare --list L --dir D              read D/<id>/answers.json, write state/blind/<id>.json

Each report is checked once per run, before its first review. Later rounds are the
reviewer's: a second blind check cost as much as the first and mostly raised false alarms.

It cannot tell whether an answer is right, only that it differs from the report. The fix
session settles which of the two is wrong.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "core" / "tools"))

import analytic_lint  # noqa: E402

OUT = Path(os.environ.get("OUTPUT_DIR", "out")).resolve()

# Values that must be the same set on both sides.
SET_KINDS = frozenset({"hosts", "users", "processes", "addresses", "count", "yesno"})
KINDS = SET_KINDS | {"time", "order"}
ADDRESS = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
CLOCK = re.compile(r"(?<![\d:])\d{2}:\d{2}(?::\d{2})?(?![\d:])")
STAMPED = re.compile(r"((?:\d{4}-\d{2}-\d{2}[ T])?\d{2}:\d{2}(?::\d{2})?)\s+(.+)")
# The report's own start and finish stamps, and a window that begins at midnight. No log
# event can confirm these.
RUN_STAMP = re.compile(r"\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?(?: UTC)?\s*")
MIDNIGHT = "00:00"
SENTENCE = re.compile(r"(?<=[.;])(?:E\d+)*\s+(?=[A-Z])")
SEQUENCE = re.compile(r"\b(?:then|before|after|earlier|later|followed|precede[sd]?|led to)\b", re.I)
CITATION = re.compile(r"(?<=[.;,])(?:E\d+)+(?=\s|$)")
OVERLAP = 20  # characters two passages must share to be about the same words
# Two logs of one act differ by a few seconds, such as a program start and its web request.
TIME_SLACK = 5
ORDER_OVERLAP = 12  # an order quote may reach only a few words into the next sentence


def _plain(text: str) -> str:
    """Letters and digits only, so spacing and citation marks cannot hide a match."""
    return re.sub(r"[^a-z0-9]", "", CITATION.sub("", text).lower())


def _overlaps(a: str, b: str, least: int = OVERLAP) -> bool:
    a, b = _plain(a), _plain(b)
    size = min(least, len(a), len(b))
    if not size:
        return False
    pieces = {a[i:i + size] for i in range(len(a) - size + 1)}
    return any(b[i:i + size] in pieces for i in range(len(b) - size + 1))


def _strings(raw: Any) -> list[str]:
    return [str(v).strip() for v in raw if str(v).strip()] if isinstance(raw, list) else []


def _dicts(raw: Any) -> list[dict[str, Any]]:
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


def _normal(kind: str, value: str) -> str:
    value = value.lower()
    match kind:
        case "hosts" if not ADDRESS.fullmatch(value):
            return value.split(".")[0]  # HOST-A and HOST-A.corp.example are one host
        case "users" | "processes":
            return re.split(r"[\\/]", value)[-1]  # without the domain or the folder
        case "addresses":
            found = ADDRESS.search(value)
            return found[0] if found else value
        case "count":
            return value.replace(",", "")
    return value


def _first_seen(stamped: list[str]) -> list[str] | None:
    """Labels in the order the logs show them, or None when an entry has no time."""
    matches = [STAMPED.fullmatch(s) for s in stamped]
    if not all(matches):
        return None
    ordered = sorted((m[1].replace("T", " "), m[2].lower()) for m in matches if m)
    return list(dict.fromkeys(label for _, label in ordered))


def _seconds(clock: str) -> int:
    hours, minutes, seconds = map(int, clock.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _same_time(said: str, found: str) -> bool:
    if said.count(":") == 1 or found.count(":") == 1:
        # Whole minutes get no slack: it would let the next event stand in for a missing one.
        return found.startswith(said)
    return abs(_seconds(said) - _seconds(found)) <= TIME_SLACK


def values_agree(kind: str, said: list[str], found: list[str]) -> bool:
    if kind == "order":
        return _first_seen(found) == [v.lower() for v in said]
    if kind == "time":
        clocks = [c for v in found for c in CLOCK.findall(v)]
        return all(any(_same_time(t, c) for c in clocks) for v in said for t in CLOCK.findall(v))
    return {_normal(kind, v) for v in said} == {_normal(kind, v) for v in found}


def _hosts_in(text: str, hosts: Iterable[str]) -> set[str]:
    return {h for h in hosts if re.search(rf"(?<![\w-]){re.escape(h)}(?![\w-])", text, re.I)}


def _question_problem(q: dict[str, Any], document: str, hosts: set[str]) -> str | None:
    quote, kind, said = str(q.get("quote", "")), str(q.get("kind", "")), _strings(q.get("report"))
    label = quote[:100] or "a question with no quote"
    if not _plain(quote) or _plain(quote) not in document:
        return f"Not a quote from the report: {label}"
    if kind not in KINDS:
        return f"No valid kind given: {label}"
    if not said or not str(q.get("question", "")).strip():
        return f"Question or report values missing: {label}"
    if kind == "hosts" and (named := _hosts_in(quote, hosts)) != {_normal(kind, v) for v in said}:
        return (f"The quote names {', '.join(sorted(named)) or 'no host'} but the values are "
                f"{', '.join(said)}. Quote only the words about this behaviour: {label}")
    if kind in ("order", "yesno"):  # the labels belong in the question; yes or no is no hint
        return None
    if leaked := [v for v in said if _plain(_normal(kind, v)) in _plain(str(q["question"]))
                  and kind != "count"]:
        return f"The question gives away the answer {', '.join(leaked)}: {label}"
    return None


def question_problems(sheet: dict[str, Any], blocks: list[str]) -> list[str]:
    """What the question list gets wrong or leaves out; empty when it is complete."""
    questions = _dicts(sheet.get("questions"))
    if not questions:
        return ["No questions were written for this report."]
    window = sheet.get("window") or {}
    if not all(isinstance(window.get(k), int) for k in ("earliest", "latest")):
        return ["The window needs `earliest` and `latest` as epoch numbers."]
    hosts = {_normal("hosts", h) for h in _strings(sheet.get("hosts"))}
    document = _plain(" ".join(blocks))
    problems = [p for q in questions if (p := _question_problem(q, document, hosts))]

    skipped = [str(s.get("quote", "")) for s in _dicts(sheet.get("skipped"))
               if str(s.get("reason", "")).strip()]
    # A search is not a claim.
    prose = [b for b in blocks if "index=" not in b and not RUN_STAMP.fullmatch(b)]
    for kind, pattern in (("addresses", ADDRESS), ("time", CLOCK)):
        asked = {m for q in questions if q.get("kind") == kind
                 for v in _strings(q.get("report")) for m in pattern.findall(v)}
        asked |= {m for s in skipped for m in pattern.findall(s)} | {MIDNIGHT}
        if missing := sorted(set(pattern.findall("\n".join(prose))) - asked):
            problems.append(f"In the report but in no {kind} question: {', '.join(missing)}")

    sentences = dict.fromkeys(s.strip() for b in prose for s in SENTENCE.split(b))
    for sentence in sentences:
        if any(_overlaps(sentence, s) for s in skipped):
            continue
        near = [q for q in questions if _overlaps(sentence, str(q.get("quote", "")))]
        covered = {_normal("hosts", v) for q in near if q.get("kind") == "hosts"
                   for v in _strings(q.get("report"))}
        if left := _hosts_in(sentence, hosts) - covered:
            problems.append(f"No hosts question for {', '.join(sorted(left))}: {sentence[:160]}")
        if SEQUENCE.search(sentence) and not any(
                q.get("kind") == "order"
                and _overlaps(sentence, str(q.get("quote", "")), ORDER_OVERLAP) for q in questions):
            problems.append(f"No order question: {sentence[:160]}")
    return problems


def order_readback(sheet: dict[str, Any]) -> list[str]:
    """Each recorded order as a sentence. One recorded backwards hides a real error."""
    return [f'Check this order: the report says {", then ".join(_strings(q.get("report")))}. '
            f'Quote: "{q.get("quote")}"'
            for q in _dicts(sheet.get("questions")) if q.get("kind") == "order"]


def blind_sheet(sheet: dict[str, Any]) -> dict[str, Any]:
    """The questions without the report's words or values."""
    asked = []
    for number, q in enumerate(_dicts(sheet.get("questions")), 1):
        entry = {"id": f"q{number}", "kind": q.get("kind"), "question": q.get("question")}
        if q.get("kind") == "order":
            entry["items"] = sorted(_strings(q.get("report")))  # sorted: no hint of the order
        asked.append(entry)
    return {"window": sheet.get("window"), "index": sheet.get("index"), "questions": asked}


def mismatches(sheet: dict[str, Any], answers: dict[str, Any]) -> list[dict[str, Any]]:
    """Every question whose blind answer differs from the report."""
    by_id = {str(a.get("id")): a for a in _dicts(answers.get("answers"))}
    rows = []
    for number, q in enumerate(_dicts(sheet.get("questions")), 1):
        answer = by_id.get(f"q{number}", {})
        said, found = _strings(q.get("report")), _strings(answer.get("values"))
        if found and values_agree(str(q.get("kind")), said, found):
            continue
        rows.append({"quote": q.get("quote"), "question": q.get("question"), "report": said,
                     "logs": found, "evidence": str(answer.get("evidence", ""))})
    return rows


def issue(row: dict[str, Any]) -> str:
    """One line for the fix session and for a person."""
    found = ", ".join(row["logs"]) or "no answer"
    return (f"The report says {', '.join(row['report'])}. A separate check of the logs found "
            f"{found}. Asked: {row['question']} (\"{str(row['quote'])[:120]}\")")


def blind_issues(out: Path, ident: str, doc: Path, round_no: int) -> list[str]:
    """What the blind check holds against a report, until a fix pass has rebuilt it."""
    path = _result_path(out, ident)
    result = _read(path)
    rebuilt = result is not None and path.stat().st_mtime < doc.stat().st_mtime
    if result is None or (rebuilt and round_no == 1):
        return ["The blind check of the facts did not finish for this report."]
    if rebuilt:  # the fix pass settled the differences and the reviewer confirms them
        return []
    return _strings(result.get("question_problems")) + [
        issue(r) for r in _dicts(result.get("mismatches"))]


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _result_path(out: Path, ident: str) -> Path:
    return out / "state" / "blind" / f"{ident}.json"


def _sheet_path(ident: str) -> Path:
    return OUT / "state" / "_work" / "questions" / f"{ident}.json"


def cmd_pending(batch: list[dict[str, str]], since: float, out: Path) -> int:
    def checked(ident: str) -> bool:
        path = _result_path(OUT, ident)
        return path.exists() and path.stat().st_mtime >= since

    todo = [item for item in batch if not checked(item["id"])]
    if not todo:
        return 3
    _write(out, {"batch": todo})
    return 0


def cmd_prepare(batch: list[dict[str, str]], folder: Path) -> int:
    for item in batch:
        sheet = _read(_sheet_path(item["id"]))
        if sheet is None or not _dicts(sheet.get("questions")):
            print(f"[blind] {item['id']}: no question list")
            return 1
        _write(folder / item["id"] / "questions.json", blind_sheet(sheet))
        print(f"[blind] {item['id']}: {len(sheet['questions'])} questions, "
              f"{len(_dicts(sheet.get('skipped')))} sentences set aside")
    return 0


def cmd_compare(batch: list[dict[str, str]], folder: Path) -> int:
    for item in batch:
        answers = _read(folder / item["id"] / "answers.json")
        if answers is None:
            print(f"[blind] {item['id']}: no answers")
            return 1
        sheet = _read(_sheet_path(item["id"])) or {}
        rows = mismatches(sheet, answers)
        gaps = question_problems(sheet, analytic_lint.read_blocks(OUT / item["path"]))
        _write(_result_path(OUT, item["id"]), {
            "id": item["id"], "question_problems": gaps, "mismatches": rows,
            "sheet": sheet, "answers": answers.get("answers")})
        print(f"[blind] {item['id']}: {len(rows)} answers differ from the report, "
              f"{len(gaps)} gaps in the questions")
    return 0


def cmd_questions(sheet_path: Path, report: Path) -> int:
    sheet = _read(sheet_path)
    if sheet is None:
        print(f"cannot read {sheet_path}")
        return 2
    problems = question_problems(sheet, analytic_lint.read_blocks(report))
    print("\n".join(problems) or f"{len(sheet['questions'])} questions, nothing left out")
    print("\n".join(order_readback(sheet)))
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    own = sub.add_parser("questions")
    own.add_argument("sheet", type=Path)
    own.add_argument("report", type=Path)
    due = sub.add_parser("pending")
    due.add_argument("--list", type=Path, required=True)
    due.add_argument("--since", type=float, required=True, help="start of the run, epoch seconds")
    due.add_argument("--out", type=Path, required=True)
    for name in ("prepare", "compare"):
        step = sub.add_parser(name)
        step.add_argument("--list", type=Path, required=True)
        step.add_argument("--dir", type=Path, required=True)
    args = ap.parse_args()
    if args.cmd == "questions":
        return cmd_questions(args.sheet, args.report)
    batch = _dicts((_read(args.list) or {}).get("batch"))
    if args.cmd == "pending":
        return cmd_pending(batch, args.since, args.out)
    return (cmd_prepare if args.cmd == "prepare" else cmd_compare)(batch, args.dir)


if __name__ == "__main__":
    raise SystemExit(main())
