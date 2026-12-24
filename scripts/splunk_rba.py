#!/usr/bin/env python3
"""Install the risk alerting app in the local Splunk container and replay the demo day.

    python scripts/splunk_rba.py install   # copy splunk/genelabs_rba into Splunk
    python scripts/splunk_rba.py replay    # run every risk rule over the BOTSv3 day
    python scripts/splunk_rba.py status    # show the scores and any alerts raised

Everything runs inside the container, which already holds the admin password in its own
environment, so no credential passes through this script or its output.
"""
from __future__ import annotations

import argparse
import configparser
import io
import json
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

APP = "genelabs_rba"
APP_DIR = Path(__file__).resolve().parent.parent / "splunk" / APP
RULE_PREFIX = "Risk - "
ALERT_NAME = "RBA Alert - Risk Threshold Exceeded"
# The BOTSv3 activity: all but a few stray events fall on this one day, in UTC.
DEMO_EARLIEST = "2018-08-20T00:00:00+00:00"
DEMO_LATEST = "2018-08-21T00:00:00+00:00"
NAMESPACE = f"/servicesNS/nobody/{APP}"
# The rules are short; more at once would crowd out other searches on a laptop.
PARALLEL_RULES = 3


def in_container(container: str, script: str, *args: str, stdin: bytes | None = None,
                 timeout: int = 120) -> bytes:
    """Run a shell script in the container as the splunk user and return its output."""
    cmd = ["docker", "exec", "-i", "-u", "splunk", container, "sh", "-c", script, "sh", *args]
    done = subprocess.run(cmd, input=stdin, capture_output=True, timeout=timeout, check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode(errors="replace").strip()[:500]
                           or f"exit code {done.returncode}")
    return done.stdout


def rest(container: str, path: str, data: dict[str, str] | None = None) -> bytes:
    """Call the Splunk API. A POST is sent when data is given; an HTTP error raises."""
    fields: list[str] = []
    for key, value in (data or {}).items():
        fields += ["--data-urlencode", f"{key}={value}"]
    method = ["-X", "POST"] if data is not None else []
    # The certificate check is off because this never leaves the container's own loopback.
    script = ('url="https://localhost:8089$1"; shift; '
              'curl -sSk --fail -m 100 -u "admin:$SPLUNK_PASSWORD" "$@" "$url" '
              '|| { echo "Splunk refused $url" >&2; exit 1; }')
    return in_container(container, script, path, *method, *fields)


def search(container: str, spl: str) -> list[dict]:
    """Run a search over all time in the app and return its rows."""
    raw = rest(container, f"{NAMESPACE}/search/jobs",
               {"search": spl, "exec_mode": "oneshot", "output_mode": "json",
                "earliest_time": "0", "latest_time": "now", "count": "0"})
    return json.loads(raw).get("results", [])


def load_searches() -> configparser.RawConfigParser:
    """Read savedsearches.conf, the one list of rules."""
    conf = configparser.RawConfigParser(strict=True, delimiters=("=",), comment_prefixes=("#",))
    conf.read(APP_DIR / "default" / "savedsearches.conf", encoding="utf-8")
    return conf


def rule_names() -> list[str]:
    return [name for name in load_searches().sections() if name.startswith(RULE_PREFIX)]


def pack_app() -> bytes:
    """Return the app folder as a tar.gz with Unix line endings, whatever git checked out."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(p for p in APP_DIR.rglob("*") if p.is_file()):
            body = path.read_bytes().replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(f"{APP}/{path.relative_to(APP_DIR).as_posix()}")
            info.size, info.mode = len(body), 0o644
            tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def install(container: str) -> int:
    in_container(container, "tar xzf - -C /opt/splunk/etc/apps", stdin=pack_app())
    # Reload instead of restarting, so nothing else using this Splunk is interrupted.
    # The app list comes first: the others cannot see a new app until it is loaded.
    for path in ("/services/apps/local/_reload", "/services/data/indexes/_reload",
                 "/services/data/transforms/lookups/_reload", "/services/admin/macros/_reload",
                 "/services/data/ui/views/_reload", "/services/data/ui/nav/_reload",
                 "/services/saved/searches/_reload"):
        rest(container, path, {})
    print(f"installed {APP}: {len(rule_names())} rules and 1 alert")
    return 0


def replay_rule(container: str, name: str) -> int:
    """Run one rule over the demo day and return how many risk events it wrote."""
    spl = load_searches()[name]["search"]
    raw = rest(container, f"{NAMESPACE}/search/jobs",
               {"search": spl, "exec_mode": "oneshot", "output_mode": "json", "count": "0",
                "earliest_time": DEMO_EARLIEST, "latest_time": DEMO_LATEST})
    body = json.loads(raw)
    problems = [m["text"] for m in body.get("messages", []) if m.get("type") in ("ERROR", "FATAL")]
    if problems:
        raise RuntimeError("; ".join(problems)[:500])
    return len(body.get("results", []))


def replay(container: str) -> int:
    failed = 0
    names = rule_names()
    with ThreadPoolExecutor(max_workers=PARALLEL_RULES) as pool:
        jobs = {name: pool.submit(replay_rule, container, name) for name in names}
        for name, job in jobs.items():
            try:
                print(f"{job.result():>4} new  {name}")
            except (RuntimeError, ValueError, subprocess.TimeoutExpired) as err:
                failed += 1
                print(f"FAILED    {name}: {err}", file=sys.stderr)
    print("The alert runs every 5 minutes and raises anything newly over the limit.")
    return 1 if failed else 0


def status(container: str) -> int:
    for row in search(container, "`rba_scores` | fields entity score tactics rule_names"):
        names = row["rule_names"]
        listed = ", ".join(names) if isinstance(names, list) else names
        print(f"{row['score']:>4}  {row['tactics']} stages  {row['entity']}: {listed}")
    path = f"{NAMESPACE}/alerts/fired_alerts/{quote(ALERT_NAME)}?output_mode=json&count=0"
    try:
        entries = json.loads(rest(container, path)).get("entry", [])
        # One entry covers one run of the alert, which can raise several people at once.
        fired = sum(int(e["content"].get("triggered_alerts") or 1) for e in entries)
    except RuntimeError:  # Splunk answers 404 until the alert has fired once
        fired = 0
    print(f"alerts raised: {fired}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("install", "replay", "status"))
    ap.add_argument("--container", default="splunk", help="name of the Splunk container")
    args = ap.parse_args()
    actions = {"install": install, "replay": replay, "status": status}
    try:
        return actions[args.action](args.container)
    except (RuntimeError, subprocess.TimeoutExpired, FileNotFoundError) as err:
        print(f"splunk_rba: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
