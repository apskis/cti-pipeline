"""The code half of the hunt review: do the report's values match the reviewer's?"""

import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from claim_check import claim_problems  # noqa: E402

REPORT = [
    "Tool X ran on HOST-A and HOST-B.E7 A download ran. Stagers then ran at 10:01.",
    "The source was 10.0.0.5.",
    "index=x src=10.9.9.9 earliest=1",
]


def claim(quote: str, kind: str, report: list[str], logs: list[str]) -> dict[str, Any]:
    return {"quote": quote, "kind": kind, "report": report, "logs": logs, "result": "holds"}


HOSTS = claim("Tool X ran on HOST-A and HOST-B", "hosts",
              ["HOST-A", "HOST-B"], ["HOST-B.corp.example", "host-a"])
ORDER = claim("A download ran. Stagers then ran", "order", ["download", "stagers"],
              ["10:00:10 download", "10:01:41 stagers"])
TIME = claim("Stagers then ran at 10:01", "time", ["10:01"], ["10:01:41"])
ADDRESS = claim("The source was 10.0.0.5", "addresses", ["10.0.0.5"], ["10.0.0.5"])


class ClaimProblems(unittest.TestCase):
    def _problems(self, *swap: tuple[dict[str, Any], dict[str, Any]], **review: Any) -> list[str]:
        claims = [HOSTS, ORDER, TIME, ADDRESS]
        for old, changes in swap:
            claims[claims.index(old)] = {**old, **changes}
        return claim_problems({"claims": claims, **review}, REPORT)

    def test_matching_values_pass(self) -> None:
        self.assertEqual(self._problems(), [])

    def test_host_the_report_left_out_is_caught(self) -> None:
        [problem] = self._problems((HOSTS, {"logs": ["HOST-A", "HOST-B", "HOST-C"]}))
        self.assertIn("HOST-C", problem)

    def test_wrong_order_is_caught_by_first_time(self) -> None:
        logs = ["11:57:15 download", "09:59:48 stagers", "12:30:00 stagers"]
        [problem] = self._problems((ORDER, {"logs": logs}))
        self.assertIn("Marked as holding", problem)

    def test_order_needs_times(self) -> None:
        self.assertEqual(len(self._problems((ORDER, {"logs": ["download", "stagers"]}))), 1)

    def test_wrong_address_and_wrong_time_are_caught(self) -> None:
        self.assertEqual(len(self._problems((ADDRESS, {"logs": ["10.0.0.9"]}))), 1)
        self.assertEqual(len(self._problems((TIME, {"logs": ["10:02:00"]}))), 1)

    def test_reworded_claim_is_refused(self) -> None:
        reworded = {"quote": "Hosts that ran it include HOST-A and HOST-B"}
        [problem] = self._problems((HOSTS, reworded))
        self.assertIn("Not a quote", problem)

    def test_value_the_quote_does_not_say_is_refused(self) -> None:
        both = ["HOST-A", "HOST-B", "HOST-C"]
        [problem] = self._problems((HOSTS, {"report": both, "logs": both}))
        self.assertIn("does not say HOST-C", problem)

    def test_address_or_time_nobody_compared_is_listed(self) -> None:
        problems = claim_problems({"claims": [HOSTS, ORDER]}, REPORT)
        self.assertEqual(len(problems), 2)
        self.assertIn("10.0.0.5", problems[0])
        self.assertNotIn("10.9.9.9", problems[0])  # only in a search

    def test_run_stamps_and_window_edges_are_not_claims(self) -> None:
        extra = ["2026-12-24  18:37 UTC", "Window 2018-08-20 00:00 UTC to 2018-08-21 00:00 UTC."]
        claims = [HOSTS, ORDER, TIME, ADDRESS]
        self.assertEqual(claim_problems({"claims": claims}, REPORT + extra), [])

    def test_wrong_claim_needs_a_finding(self) -> None:
        wrong = (HOSTS, {"logs": ["HOST-A"], "result": "wrong"})
        self.assertIn("no finding", self._problems(wrong)[0])
        self.assertEqual(self._problems(wrong, findings=[{"problem": "only A"}]), [])


if __name__ == "__main__":
    unittest.main()
