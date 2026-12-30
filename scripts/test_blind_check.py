"""The code half of the blind check: complete questions, no hints, honest comparing."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import blind_check as bc  # noqa: E402

REPORT = [
    "A download ran on HOST-A.E7 Stagers then ran at 10:01 on HOST-A and HOST-B.",
    "Parents were p.exe on HOST-A, and q.exe on HOST-B.",
    "The source was 10.0.0.5.",
    "index=x src=10.9.9.9 earliest=1",
    "2026-12-24  18:37 UTC",
]


def ask(quote: str, kind: str, question: str, *report: str) -> dict[str, Any]:
    return {"quote": quote, "kind": kind, "question": question, "report": list(report)}


DOWNLOAD = ask("A download ran on HOST-A", "hosts", "Where did the download run?", "HOST-A")
STAGERS = ask("Stagers then ran at 10:01 on HOST-A and HOST-B", "hosts",
              "Where did stagers run?", "HOST-A", "HOST-B")
ORDER = ask("A download ran on HOST-A. Stagers then ran", "order",
            "When did each first happen?", "download", "stagers")
TIME = ask("Stagers then ran at 10:01", "time", "When did stagers run?", "10:01")
PARENT_P = ask("Parents were p.exe on HOST-A", "hosts", "Where did p.exe start one?", "HOST-A")
PARENT_Q = ask("and q.exe on HOST-B", "hosts", "Where did q.exe start one?", "HOST-B")
ADDRESS = ask("The source was 10.0.0.5", "addresses", "Where did it connect from?", "10.0.0.5")
ALL = [DOWNLOAD, STAGERS, ORDER, TIME, PARENT_P, PARENT_Q, ADDRESS]


def sheet(questions: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"window": {"earliest": 1, "latest": 2}, "hosts": ["HOST-A", "HOST-B.corp.example"],
            "questions": questions, **extra}


def without(*gone: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for q in ALL if q not in gone]


class Questions(unittest.TestCase):
    def _problems(self, questions: list[dict[str, Any]], **extra: Any) -> list[str]:
        return bc.question_problems(sheet(questions, **extra), REPORT)

    def test_complete_list_passes(self) -> None:
        self.assertEqual(self._problems(ALL), [])

    def test_left_out_values_and_sequences_are_listed(self) -> None:
        self.assertIn("10.0.0.5", self._problems(without(ADDRESS))[0])
        self.assertIn("10:01", self._problems(without(TIME))[0])
        self.assertIn("order", self._problems(without(ORDER))[0])
        self.assertIn("host-b", self._problems(without(PARENT_Q))[0])

    def test_two_behaviours_cannot_share_one_question(self) -> None:
        both = {**PARENT_P, "quote": "Parents were p.exe on HOST-A, and q.exe on HOST-B"}
        self.assertIn("Quote only", self._problems([*without(PARENT_P), both])[0])

    def test_question_that_gives_away_the_answer_is_refused(self) -> None:
        leaky = {**ADDRESS, "question": "Did it connect from 10.0.0.5?"}
        self.assertIn("gives away", self._problems([*without(ADDRESS), leaky])[0])

    def test_reworded_quote_is_refused(self) -> None:
        reworded = {**ADDRESS, "quote": "It came from 10.0.0.5"}
        self.assertIn("Not a quote", self._problems([*without(ADDRESS), reworded])[0])

    def test_recorded_order_is_read_back_beside_its_quote(self) -> None:
        # A trial recorded an order backwards, and the wrong report then matched the logs.
        [line] = bc.order_readback(sheet(ALL))
        self.assertIn("the report says download, then stagers", line)
        self.assertIn(ORDER["quote"], line)

    def test_the_example_order_follows_its_quote(self) -> None:
        guide = Path(__file__).resolve().parent.parent / "components/threat-hunting/task-questions.md"
        example = next(line for line in guide.read_text(encoding="utf-8").splitlines()
                       if '"kind": "order"' in line)
        self.assertLess(example.index("script runs"), example.index("tool x starts"))

    def test_sentence_set_aside_needs_a_reason(self) -> None:
        aside = {"quote": REPORT[1]}
        self.assertTrue(self._problems(without(PARENT_P, PARENT_Q), skipped=[aside]))
        reasoned = {**aside, "reason": "a repeat"}
        self.assertEqual(self._problems(without(PARENT_P, PARENT_Q), skipped=[reasoned]), [])

    def test_address_in_a_sentence_set_aside_still_needs_a_question(self) -> None:
        # A trial set a wrong address aside as "asked above" when nothing had asked about it.
        aside = {"quote": "The source was 10.0.0.5.", "reason": "repeats an address asked above"}
        self.assertIn("10.0.0.5", self._problems(without(ADDRESS), skipped=[aside])[0])
        self.assertEqual(self._problems(ALL, skipped=[aside]), [])

    def test_address_that_was_never_seen_is_covered_by_a_yes_or_no(self) -> None:
        report = [*REPORT, "Nothing contacted 10.0.0.7."]
        never = ask("Nothing contacted 10.0.0.7", "yesno", "Did a host contact the server?", "no")
        self.assertIn("10.0.0.7", bc.question_problems(sheet(ALL), report)[0])
        self.assertEqual(bc.question_problems(sheet([*ALL, never]), report), [])


class Comparing(unittest.TestCase):
    def _differs(self, question: dict[str, Any], *values: str) -> bool:
        answers = {"answers": [{"id": "q1", "values": list(values)}]}
        return bool(bc.mismatches(sheet([question]), answers))

    def test_blind_sheet_holds_nothing_the_report_says(self) -> None:
        text = json.dumps(bc.blind_sheet(sheet(ALL)))
        for secret in ("HOST-A", "HOST-B", "10.0.0.5", "10:01", "quote"):
            self.assertNotIn(secret, text)
        late_first = {**ORDER, "report": ["stagers", "download"]}
        order = bc.blind_sheet(sheet([late_first]))["questions"][0]
        self.assertEqual(order["items"], ["download", "stagers"])  # sorted, whatever was said

    def test_hosts(self) -> None:
        self.assertFalse(self._differs(STAGERS, "host-b.corp.example", "HOST-A"))
        self.assertTrue(self._differs(STAGERS, "HOST-A", "HOST-B", "HOST-C"))

    def test_order_uses_the_first_time_of_each_event(self) -> None:
        self.assertTrue(self._differs(ORDER, "09:59:48 stagers", "11:57:15 download"))
        self.assertFalse(self._differs(ORDER, "11:00:00 stagers", "09:57:15 download"))
        self.assertTrue(self._differs(ORDER, "stagers", "download"))

    def test_address_time_and_user(self) -> None:
        self.assertTrue(self._differs(ADDRESS, "10.0.0.9"))
        self.assertFalse(self._differs(TIME, "10:01:41", "11:28:40"))
        self.assertTrue(self._differs(TIME, "10:02:00"))
        user = ask("x", "users", "Who?", "CORP\\ann")
        self.assertFalse(self._differs(user, "ann"))

    def test_times_from_two_logs_may_differ_by_a_few_seconds(self) -> None:
        exact = ask("x", "time", "When?", "11:05:43")
        self.assertFalse(self._differs(exact, "11:05:40"))
        self.assertTrue(self._differs(exact, "11:05:37"))
        self.assertTrue(self._differs(TIME, "10:00:59"))  # whole minutes must match

    def test_left_out_time_is_still_a_difference(self) -> None:
        both = ask("x", "time", "When?", "11:11", "11:12")
        self.assertTrue(self._differs(both, "11:11:04", "11:13:03"))

    def test_no_answer_is_a_difference(self) -> None:
        self.assertTrue(self._differs(ADDRESS))

    def test_whole_path_from_questions_to_issues(self) -> None:
        out, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(setattr, bc, "OUT", bc.OUT)
        bc.OUT = out
        doc = out / "h.md"
        doc.write_text("\n\n".join(REPORT), encoding="utf-8")
        batch = [{"id": "TH26-01-Complete", "path": "h.md"}]
        self.assertEqual(bc.cmd_prepare(batch, folder), 1)  # no question list yet
        bc._write(bc._sheet_path("TH26-01-Complete"), sheet(ALL))
        self.assertEqual(bc.cmd_prepare(batch, folder), 0)
        self.assertEqual(bc.cmd_compare(batch, folder), 1)  # no answers yet
        good = [["HOST-A"], ["HOST-A", "HOST-B"], ["10:00:00 stagers", "09:00:00 download"],
                ["10:01:41"], ["HOST-A"], ["HOST-B"], ["10.0.0.9"]]
        answers = [{"id": f"q{i}", "values": v} for i, v in enumerate(good, 1)]
        bc._write(folder / "TH26-01-Complete" / "answers.json", {"answers": answers})
        self.assertEqual(bc.cmd_compare(batch, folder), 0)
        [only] = bc.blind_issues(out, "TH26-01-Complete", doc, 1)
        self.assertIn("found 10.0.0.9", only)

    def test_whole_report_is_checked_once_per_run(self) -> None:
        out = Path(tempfile.mkdtemp())
        self.addCleanup(setattr, bc, "OUT", bc.OUT)
        bc.OUT = out
        (out / "h.md").write_text("\n\n".join(REPORT), encoding="utf-8")
        batch = [{"id": f"TH26-0{n}-Complete", "path": "h.md"} for n in (1, 2, 3)]
        for number, saved in ((1, 200), (2, 50)):  # this run, an older run, never
            path = bc._result_path(out, f"TH26-0{number}-Complete")
            bc._write(path, {"text": REPORT})
            os.utime(path, (saved, saved))
        todo = out / "blind.json"
        self.assertEqual(bc.cmd_pending(batch, 100, todo), 0)
        self.assertEqual([i["id"] for i in json.loads(todo.read_text())["batch"]],
                         ["TH26-02-Complete", "TH26-03-Complete"])
        self.assertEqual(bc.cmd_pending(batch[:1], 100, todo), 3)


FIXED = [*REPORT[:2], "The source was 10.0.0.9.E4 Injection is seen from 09:45.", *REPORT[3:]]
NEW = ["The source was 10.0.0.9.", "Injection is seen from 09:45."]
NEW_ADDRESS = ask("The source was 10.0.0.9", "addresses", "Where did it connect from?", "10.0.0.9")
NEW_TIME = ask("Injection is seen from 09:45", "time", "When is injection seen?", "09:45")


class AfterAFix(unittest.TestCase):
    """A fix once wrote an attack at 09:45 that was only page views, and two reviews missed it."""

    def test_only_changed_sentences_are_listed(self) -> None:
        self.assertEqual(bc.changed_sentences(REPORT, FIXED), NEW)
        self.assertEqual(bc.changed_sentences(REPORT, REPORT), [])
        recited = [REPORT[0].replace("E7", "E8"), *REPORT[1:]]
        self.assertEqual(bc.changed_sentences(REPORT, recited), [])
        searched = [*REPORT, "index=x tool=y earliest=1"]
        self.assertEqual(bc.changed_sentences(REPORT, searched), [])

    def test_sequence_with_a_new_sentence_before_it_has_changed_too(self) -> None:
        fixed = ["A login came first. Stagers then ran at 10:01 on HOST-A and HOST-B."]
        self.assertEqual(len(bc.changed_sentences(REPORT, fixed)), 2)

    def test_every_changed_sentence_needs_a_question_or_a_reason(self) -> None:
        def problems(questions: list[dict[str, Any]], **extra: Any) -> list[str]:
            return bc.question_problems(sheet(questions, **extra), FIXED, NEW)

        self.assertEqual(problems([NEW_ADDRESS, NEW_TIME]), [])
        self.assertIn("Neither asked", problems([NEW_ADDRESS])[0])
        self.assertIn("did not change", problems([NEW_ADDRESS, NEW_TIME, PARENT_P])[0])
        aside = [{"quote": NEW[1], "reason": "no fact"}]
        self.assertEqual(problems([NEW_ADDRESS], skipped=aside), [])
        self.assertTrue(problems([]))

    def test_whole_path_after_a_fix(self) -> None:
        out, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(setattr, bc, "OUT", bc.OUT)
        bc.OUT = out
        ident, doc, todo = "TH26-01-Complete", out / "h.md", out / "blind.json"
        doc.write_text("\n\n".join(FIXED), encoding="utf-8")
        first = {"id": ident, "mismatches": [{"quote": "first"}], "text": REPORT}
        bc._write(bc._result_path(out, ident), first)
        self.assertEqual(bc.cmd_pending([{"id": ident, "path": "h.md"}], 0, todo), 0)
        batch = json.loads(todo.read_text())["batch"]
        self.assertEqual(batch[0]["changed"], NEW)

        bc._write(bc._sheet_path(ident), sheet([NEW_ADDRESS, NEW_TIME]))
        self.assertEqual(bc.cmd_questions(batch, ident), 0)
        self.assertEqual(bc.cmd_prepare(batch, folder), 0)
        bc._write(folder / ident / "answers.json", {"answers": [
            {"id": "q1", "values": ["10.0.0.9"]}, {"id": "q2", "values": ["11:05:43"]}]})
        self.assertEqual(bc.cmd_compare(batch, folder), 0)
        [only] = bc.blind_issues(out, ident, doc, 2)
        self.assertIn("found 11:05:43", only)
        saved = json.loads(bc._result_path(out, ident).read_text())
        self.assertEqual(saved["earlier"], [{"mismatches": [{"quote": "first"}]}])
        self.assertEqual(bc.cmd_pending(batch, 0, todo), 3)  # checked, so not due again

    def test_changes_without_a_fact_need_no_answers(self) -> None:
        out, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(setattr, bc, "OUT", bc.OUT)
        bc.OUT = out
        (out / "h.md").write_text("\n\n".join([*REPORT, "Patch the server."]), encoding="utf-8")
        batch = [{"id": "TH26-01-Complete", "path": "h.md", "changed": ["Patch the server."]}]
        aside = [{"quote": "Patch the server.", "reason": "a recommendation"}]
        bc._write(bc._sheet_path("TH26-01-Complete"), sheet([], skipped=aside))
        self.assertEqual(bc.cmd_prepare(batch, folder), 3)
        self.assertEqual(bc.cmd_compare(batch, folder), 0)
        self.assertEqual(bc.blind_issues(out, "TH26-01-Complete", out / "h.md", 2), [])


if __name__ == "__main__":
    unittest.main()
