"""Checks on the risk alerting app that need no Splunk: rule shape, house rules, packing."""
from __future__ import annotations

import csv
import io
import re
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "core" / "tools"))

import splunk_rba
from splunk_spl_lint import lint

WRITE = re.compile(r'`rba_write\("([^"]+)", (\d+), "([^"]+)", "(T\d{4}(?:\.\d{3})?)"\)`$')


class RuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conf = splunk_rba.load_searches()
        self.rules = splunk_rba.rule_names()

    def test_every_rule_writes_a_scored_event_under_its_own_name(self) -> None:
        self.assertGreaterEqual(len(self.rules), 10)
        for name in self.rules:
            with self.subTest(rule=name):
                found = WRITE.search(self.conf[name]["search"])
                self.assertIsNotNone(found)
                self.assertEqual(splunk_rba.RULE_PREFIX + found.group(1), name)

    def test_no_single_rule_can_reach_the_alert_limit(self) -> None:
        macros = (splunk_rba.APP_DIR / "default" / "macros.conf").read_text(encoding="utf-8")
        limit = int(re.search(r"\[rba_min_score\]\s+definition = (\d+)", macros).group(1))
        for name in self.rules:
            with self.subTest(rule=name):
                self.assertLess(int(WRITE.search(self.conf[name]["search"]).group(2)), limit)

    def test_the_scores_the_alert_reads_are_not_cut_short(self) -> None:
        macros = (splunk_rba.APP_DIR / "default" / "macros.conf").read_text(encoding="utf-8")
        scores = macros.split("[rba_scores]")[1]
        self.assertNotRegex(scores, r"\|\s*head\b")
        self.assertIn("sort 0 ", scores)

    def test_rules_follow_the_spl_house_rules(self) -> None:
        for name in self.rules:
            with self.subTest(rule=name):
                spl = self.conf[name]["search"].replace("`rba_data`", "index=botsv3")
                errors = lint(spl, has_time_args=True)[0]
                self.assertEqual(errors, [])

    def test_rules_are_off_and_the_alert_is_on(self) -> None:
        self.assertEqual({self.conf[n]["enableSched"] for n in self.rules}, {"0"})
        self.assertEqual(self.conf[splunk_rba.ALERT_NAME]["enableSched"], "1")


class PackTests(unittest.TestCase):
    def test_pack_has_the_app_folder_and_unix_line_endings(self) -> None:
        with tarfile.open(fileobj=io.BytesIO(splunk_rba.pack_app())) as tar:
            names = tar.getnames()
            self.assertIn(f"{splunk_rba.APP}/default/app.conf", names)
            self.assertTrue(all(n.startswith(splunk_rba.APP + "/") for n in names))
            for member in tar.getmembers():
                self.assertNotIn(b"\r\n", tar.extractfile(member).read())

    def test_git_ignores_no_app_file(self) -> None:
        # The repo ignores every data/ folder, and Splunk keeps dashboards in one. Without an
        # exception the app works here and arrives without its dashboard everywhere else.
        files = [p.relative_to(REPO).as_posix()
                 for p in splunk_rba.APP_DIR.rglob("*") if p.is_file()]
        self.assertIn("splunk/genelabs_rba/default/data/ui/views/risk_overview.xml", files)
        done = subprocess.run(["git", "check-ignore", "--no-index", *files], cwd=REPO,
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (1, ""))

    def test_identity_aliases_are_unique(self) -> None:
        path = splunk_rba.APP_DIR / "lookups" / "rba_identities.csv"
        with path.open(encoding="utf-8", newline="") as handle:
            aliases = [row["alias"].lower() for row in csv.DictReader(handle)]
        self.assertEqual(len(aliases), len(set(aliases)))


class ReplayTests(unittest.TestCase):
    def test_a_splunk_error_is_a_failure_not_zero_results(self) -> None:
        body = b'{"messages": [{"type": "FATAL", "text": "bad search"}], "results": []}'
        with (mock.patch.object(splunk_rba, "rest", return_value=body),
              self.assertRaisesRegex(RuntimeError, "bad search")):
            splunk_rba.replay_rule("splunk", splunk_rba.rule_names()[0])


if __name__ == "__main__":
    unittest.main()
