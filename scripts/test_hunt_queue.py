"""Hunt selection: the right package, once, in the right window, with demo kept apart."""

import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import hunt_queue as hq

try:
    import docx
except ImportError:  # python-docx is in the image; skip where it is not installed
    docx = None

NOW = dt.datetime(2026, 12, 24, 15, 0, tzinfo=dt.UTC)


class HuntIds(unittest.TestCase):
    def test_every_form_in_use_is_read_the_same_way(self) -> None:
        for name in ("TH26-41-ClickFix.docx", "TH-26-41-Old.docx", "2026-12-24-ClickFix-TH2641-Complete.docx",
                     "TH26-41_ClickFix.docx"):
            with self.subTest(name=name):
                self.assertEqual(hq.hunt_id_in(name), "TH26-41")
        self.assertEqual(hq.hunt_id_in("TH26-03A-Pivot.docx"), "TH26-03A")
        self.assertEqual(hq.hunt_id_in("TH26-159-Exalate.docx"), "TH26-159")

    def test_other_names_have_none(self) -> None:
        for name in ("CTI26-41.docx", "2026-12-24-ThreatHuntSummary.docx", "EARTH26-41.docx"):
            with self.subTest(name=name):
                self.assertIsNone(hq.hunt_id_in(name))


class Select(unittest.TestCase):
    PACKAGES: ClassVar[dict[str, hq.Package]] = {
        i: hq.Package(i, Path(f"{i}.docx")) for i in ("TH26-09", "TH26-100", "TH26-99", "TH26-99A")
    }

    def ids(self, done: set[str], wanted: str = "", limit: int = 1) -> list[str]:
        return [p.hunt_id for p in hq.select(self.PACKAGES, done, wanted, limit)]

    def test_newest_unhunted_first_by_number(self) -> None:
        self.assertEqual(self.ids(set()), ["TH26-100"])
        self.assertEqual(self.ids({"TH26-100"}, limit=9), ["TH26-99A", "TH26-99", "TH26-09"])
        self.assertEqual(self.ids(set(self.PACKAGES)), [])

    def test_one_hunt_can_be_asked_for(self) -> None:
        self.assertEqual(self.ids(set(), wanted="th26-09"), ["TH26-09"])
        for done, wanted in ((set(), "nonsense"), (set(), "TH26-55"), ({"TH26-09"}, "TH26-09")):
            with self.subTest(wanted=wanted), self.assertRaises(hq.QueueError):
                self.ids(done, wanted=wanted)


@unittest.skipIf(docx is None, "python-docx not installed")
class Brief(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mounted, self.out = self.root / "mounted", self.root / "out"
        self.package(self.mounted / "TH26-41-ClickFix.docx")
        self.package(self.mounted / "TH26-40-Older.docx")
        patch = mock.patch.dict(os.environ, {"OUTPUT_DIR": str(self.out)})
        patch.start()
        self.addCleanup(patch.stop)

    def package(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        document = docx.Document()
        document.add_paragraph("Hypothesis 1")
        document.add_table(rows=1, cols=2).rows[0].cells[1].text = "in a table"
        document.add_paragraph("After the table")
        document.save(str(path))

    def brief(self, **env: str) -> dict:
        return hq.build_brief({"HUNT_PACKAGES_DIR": str(self.mounted), **env}, NOW, self.out / "work")

    def test_live_window_is_the_last_14_days_and_one_hunt(self) -> None:
        brief = self.brief()
        self.assertFalse(brief["demo"])
        self.assertEqual(brief["window"]["latest"] - brief["window"]["earliest"], 14 * 86400)
        self.assertEqual(brief["window"]["latest"], int(NOW.timestamp()))
        self.assertEqual([h["id"] for h in brief["hunts"]], ["TH26-41"])
        text = Path(brief["hunts"][0]["text"]).read_text(encoding="utf-8")
        self.assertLess(text.index("in a table"), text.index("After the table"))

    def test_demo_is_the_bots_day_and_says_so(self) -> None:
        brief = self.brief(HUNT_DATASET="botsv3")
        self.assertEqual((brief["window"]["earliest"], brief["window"]["latest"]), (1534723200, 1534809600))
        self.assertEqual(brief["index"], "botsv3")
        self.assertIn("DEMONSTRATION DATA", brief["notice"])
        self.assertIn("not GeneLabs telemetry", brief["notice"])

    def test_a_demo_report_does_not_mark_the_live_hunt_done(self) -> None:
        self.package(self.out / "hunts/archive/demo-botsv3/2026-12-24-DEMO-X-TH26-41-Complete.docx")
        demo = self.brief(HUNT_DATASET="botsv3")
        self.assertEqual([h["id"] for h in demo["hunts"]], ["TH26-40"])
        self.assertEqual([h["id"] for h in self.brief()["hunts"]], ["TH26-41"])

    def test_bad_settings_are_refused(self) -> None:
        for env in ({"HUNT_LIMIT": "0"}, {"HUNT_LIMIT": "99"}, {"HUNT_LIMIT": "two"}, {"HUNT_DATASET": "botsv9"}):
            with self.subTest(env=env), self.assertRaises(hq.QueueError):
                self.brief(**env)

    def test_exit_codes_and_a_stale_brief(self) -> None:
        target = self.out / "state/_work/hunt-brief.json"
        with mock.patch.dict(os.environ, {"HUNT_PACKAGES_DIR": str(self.mounted), "HUNT_ID": "TH26-41"}):
            self.assertEqual(hq.main([]), 0)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["hunts"][0]["id"], "TH26-41")
        with mock.patch.dict(os.environ, {"HUNT_ID": "TH26-77"}):
            self.assertEqual(hq.main([]), 2)
        self.assertFalse(target.exists())
        with mock.patch.dict(os.environ, {"HUNT_ID": "", "HUNT_PACKAGES_DIR": ""}):
            self.assertEqual(hq.main([]), hq.NOTHING_TO_HUNT)


class ComponentWiring(unittest.TestCase):
    """The names in component.yaml, the launcher map and the allow list have to agree."""

    def test_each_server_exists_and_its_tools_are_allowed(self) -> None:
        manifest = (REPO / "components/threat-hunting/component.yaml").read_text(encoding="utf-8")
        listed = re.search(r"^enabled_servers: \[(.*)\]", manifest, re.MULTILINE)
        servers = [name.strip() for name in listed.group(1).split(",")]
        self.assertIn("splunk-mcp-server", servers)
        source = (REPO / "deploy/gen_mcp_config.py").read_text(encoding="utf-8")
        settings = json.loads((REPO / "core/.claude/settings.json").read_text(encoding="utf-8"))
        for name in servers:
            with self.subTest(server=name):
                self.assertIn(f'"{name}": "', source)
                self.assertTrue(any(rule.startswith(f"mcp__{name}__")
                                    for rule in settings["permissions"]["allow"]))


if __name__ == "__main__":
    unittest.main()
