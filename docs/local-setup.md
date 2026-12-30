# Run the pipeline locally

Runs any component on your own machine, in the same container image the cloud uses, on
your Claude Max (or Pro) plan. Nothing is billed per token and no cloud account is
needed after the one-time state copy in step 4.

How it differs from the cloud run:

| Piece   | Cloud (AWS)                 | Local                              |
|---------|-----------------------------|------------------------------------|
| Trigger | EventBridge Scheduler cron  | You run a script (or your own cron) |
| Compute | Fargate Spot task           | Docker on your machine             |
| Model   | Bedrock, billed per token   | Your Claude plan                   |
| State   | `s3://<bucket>/<component>/`| `out/<component>/`                 |
| Keys    | Secrets Manager             | `.env` file (gitignored)           |
| Switch  | `CLOUD=aws`                 | `CLOUD=local`                      |

## 1. Install the prerequisites

- **Docker Desktop** (Windows or macOS) or Docker Engine (Linux). Check: `docker version`.
- **Claude Code CLI**, only to mint the token: `npm install -g @anthropic-ai/claude-code`.
- **AWS CLI**, only for the one-time state copy in step 4. Skip it for a fresh start.
- This repo, cloned and up to date: `git pull`.

## 2. Get a Claude plan token

```
claude setup-token
```

Approve in the browser and copy the token it prints. It is tied to your account, so
treat it like a password: it goes only in `.env`, which git ignores and the Docker build
excludes (`.dockerignore`).

## 3. Create your `.env`

```
cp .env.example .env          # PowerShell: Copy-Item .env.example .env
```

Fill in `CLAUDE_CODE_OAUTH_TOKEN` and whichever feed keys you have (NVD, OTX, Shodan are
free). An empty key just skips that source; the run says so in its output.
`ANTHROPIC_MODEL=opus` uses Opus on Max; set `sonnet` if you hit plan limits.

## 4. Seed the prior state (once, strongly recommended)

Each component's dedup log, registers, next IDs and past deliverables decide what a run
treats as already done. Seed them and the first local run reports only what is new;
skip this and it re-drafts bulletins that already exist, with new IDs.

**From a zip export.** This is the route for the AWS deployment that ran until
2026-10-06: it was torn down, bucket included, so there is nothing left to sync from.
The export holds 99 bulletins, 29 hunt packages, both register workbooks and every state
ledger.

The zip's top level is the component folders themselves (`bulletin-scan/`,
`reporting/`, ...), so extract it **into `out/`**, not into the repo root:

```
mkdir -p out && unzip -o cti-pipeline-output.zip -d out
```

```powershell
New-Item -ItemType Directory -Force out | Out-Null
Expand-Archive -Path cti-pipeline-output.zip -DestinationPath out -Force
```

Check it landed right: `out/bulletin-scan/state/dedup-log.md` should exist. If you instead
see `bulletin-scan/` in the repo root, it went one level too high; move those folders into
`out/`.

**From a live bucket**, if you have another deployment running:

```
scripts/pull-cloud-state.sh my-bucket      # PowerShell: .\scripts\pull-cloud-state.ps1 -Bucket my-bucket
```

Read only on the AWS side. Do it **after** the last cloud run you care about and
**before** pausing the schedules, so nothing is lost in between.

## 5. Run a component

```
scripts/run-local.sh bulletin-scan          # PowerShell: .\scripts\run-local.ps1 bulletin-scan
```

The first run builds the image (a few minutes). Later runs reuse it; add `--build`
(PowerShell `-Build`) after a `git pull`. Other components:

| Component            | Cloud cadence      | Notes                                  |
|----------------------|--------------------|----------------------------------------|
| `bulletin-scan`      | Mon, Wed, Fri      | Needs NVD and OTX keys for best output |
| `perimeter-scan`     | Monday             | Needs the Shodan key. No-op until it shares an advisories folder with `bulletin-scan` |
| `reporting`          | Monday + quarterly | `MODE=quarterly` for the quarterly brief (PowerShell `-Mode quarterly`) |
| `threat-hunting`     | Not scheduled yet  | Needs Splunk, see "Run a threat hunt" below |
| `documentation-sync` | 1st of the month   | No-op until the plan documents and `cti.config.json` are supplied |

The two no-op components still start a Claude session, about a dollar of plan usage each
at API prices, to report that they have nothing to do. Leave them out of any schedule.

`bulletin-scan` runs up to `BUILD_PASSES` builder passes (default 2, four items each).
Set `BUILD_PASSES=8` in `.env` to clear a backlog in one run.

To build a backlog the last scan left without paying for another scan, skip the scan
for one run. Both settings come from your shell and override `.env`:

```
SKIP_SCAN=1 BUILD_PASSES=12 scripts/run-local.sh bulletin-scan
```

```powershell
$env:SKIP_SCAN = "1"; $env:BUILD_PASSES = "12"; .\scripts\run-local.ps1 bulletin-scan
Remove-Item Env:SKIP_SCAN, Env:BUILD_PASSES
```

After the builder passes the Reviewer checks what this run built and writes
`out/bulletin-scan/state/reviews/<ID>.json`; the console shows each verdict in the
reader. To review older documents without a scan, set `SKIP_SCAN=1` and `REVIEW_ALL=1`.
It checks `REVIEW_BATCH` documents (default 6) per run. `REVIEW=0` turns the pass off.

### Run a threat hunt

`threat-hunting` takes a hunt package `bulletin-scan` wrote, tests it against Splunk and
files a report in `out/threat-hunting/hunts/archive/`. It needs a Splunk with the
[Splunk MCP Server](https://splunkbase.splunk.com/app/7931) app and a token from that app.

1. Put these in `.env`. For a Splunk in Docker on this machine:

   | Name | Value |
   |---|---|
   | `SPLUNK_MCP_URL` | `https://host.docker.internal:8089/services/mcp` |
   | `SPLUNK_MCP_TOKEN` | the token on its own, without the word Bearer |
   | `SPLUNK_MCP_VERIFY_TLS` | `false`, because a local Splunk signs its own certificate. Any host that is not this machine refuses it |

2. Rebuild the image after a `git pull`: `docker build -f deploy/Dockerfile -t cti-pipeline:local .`
3. Test the connection. This makes no model call and prints the two tools the hunter may use:

   ```
   docker run --rm --env-file .env --entrypoint python3 cti-pipeline:local core/threatpipe/splunk_launcher.py --check
   ```

4. Run one hunt on the BOTS v3 demo data:

   ```
   HUNT_DATASET=botsv3 HUNT_ID=TH26-41 scripts/run-local.sh threat-hunting
   ```

   ```powershell
   $env:HUNT_DATASET = "botsv3"; $env:HUNT_ID = "TH26-41"; .\scripts\run-local.ps1 threat-hunting
   Remove-Item Env:HUNT_DATASET, Env:HUNT_ID
   ```

The bridge passes through only `splunk_run_query` and `splunk_get_info`, whatever the token
allows. A token for a Splunk user who can only search is still safer than an admin one.

What the settings do:

- `HUNT_DATASET=botsv3` searches the `botsv3` index over 20 August 2018 (UTC), the day the
  demo events fall on. The reports say they are demonstration data and go to
  `hunts/archive/demo-botsv3/`, so a demo never marks a package as hunted for real. Leave it
  empty for the last 14 days of live data. A Splunk that holds only BOTS has none, and the
  run says so and stops.
- `HUNT_ID` picks one package. Without it the newest package with no report is next.
- `HUNT_LIMIT` is the most hunts in one run, 1 by default and 12 at most.
- `SELF_CHECK_ROUNDS` is the most review rounds, 3 by default.

After the hunt the report is checked, in up to three rounds:

1. **Blind check.** One session turns the report into questions with the answers left out. A
   second session answers them from Splunk without being shown the report. Code compares the
   two, and also lists any address, clock time or host in the report that no question covered.
   The first round covers the whole report. Later rounds cover only the sentences a fix changed.
2. **Review.** The Reviewer reads the report and checks whether the searches support its
   conclusions, and whether a lead was left open.
3. **Fix.** A fix session settles every difference in Splunk and rebuilds the report. In the
   next round the Reviewer confirms the differences, and the blind check covers the changes.

`out/threat-hunting/state/guardrails/` says whether the report was cleared or needs a person,
and `out/threat-hunting/state/blind/` holds every question and answer. Read the first before
you use a report: a report file exists as soon as the hunt ends, cleared or not. Cleared means
the checks found nothing more to fix, not that every line is right, so check the facts you plan
to act on. `REVIEW=0` turns the checks off.

Expect the checks to cost more than the hunt. In the latest trial, on 30 December 2026, one
finished report took about 115 minutes and $33 at API prices, against $7 for the hunt. The
report was cleared in round 2 with all three of its known errors fixed. One new appendix line
was too broad: it called every curl entry in a shell history a Splunk Stream install, when only
three of the ten are. The question session had set that line aside as already asked. Earlier
trials cleared reports that still had a wrong fact in them. So treat a cleared report as checked,
not as proven. The fix notes are in `out/threat-hunting/state/_work/fixes/`.

To check a report you already have, without hunting again:

```powershell
$env:SKIP_SCAN = "1"; $env:REVIEW_ALL = "1"; .\scripts\run-local.ps1 threat-hunting
Remove-Item Env:SKIP_SCAN, Env:REVIEW_ALL
```

Packages come from `out/bulletin-scan/hunts/packages`, mounted read only. The packages
describe 2026 threats and the demo data is from 2018, so expect many INCONCLUSIVE verdicts.
Packages about behaviour (phishing, stolen cloud keys, odd process launches) show more than
packages about one product flaw.

## 6. Check the result

- The log ends with a `[cost]` line per Claude session. On your plan the dollar figure is
  what the run *would* cost at API prices, not a charge.
- Deliverables land in `out/<component>/` (bulletins, registers, reports). The scan
  report is `out/bulletin-scan/reports/scan-YYYY-MM-DD.md`.
- `out/<component>/state/cost-log.jsonl` keeps the history of every run.

## 7. Then pause the cloud

Once a local run of each component you need has worked, pause the five schedules in the
`cti-pipeline` EventBridge Scheduler group (AWS console, or ask Claude). Pausing keeps
everything deployed for a later restart and stops all model spend; the idle setup costs a
few dollars a month for secrets and image storage. See `docs/aws-setup-guide.md` to bring
it back.

## Optional: run it on a schedule locally

The machine has to be on at the run time.

- **macOS / Linux** (`crontab -e`), Mon/Wed/Fri 09:00:
  `0 9 * * 1,3,5 cd /path/to/cti-pipeline && scripts/run-local.sh bulletin-scan >> logs/bulletin.log 2>&1`
- **Windows**: run `.\scripts\register-schedule.ps1` once. It creates two tasks under
  `CTI Pipeline` in Task Scheduler: `bulletin-scan` Mon/Wed/Fri 09:00 and weekly
  `reporting` Mon 11:00. Each starts Docker Desktop if needed and logs to
  `logs\<component>-<mode>-<date>.log`. Remove them with `-Remove`.

Keep in mind that a Max plan has rolling usage limits shared with your own interactive
use, and it is a personal subscription: fine for running your own work on demand, not a
substitute for an organisation's API or Bedrock account on a real deployment.

## Windows notes

- **Docker Desktop** needs WSL 2; the installer offers to enable it. Start Docker Desktop
  before running anything (the whale icon must say "running").
- **Claude Code** for the token: `irm https://claude.ai/install.ps1 | iex` in PowerShell,
  or `npm install -g @anthropic-ai/claude-code` if you already have Node.js.
- **Script blocked** ("running scripts is disabled on this system"): run once
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then retry.
- **Line endings** are handled for you: `.gitattributes` keeps shell scripts LF, the
  Dockerfile strips stray CRs, and `run-local.ps1` removes the CRs Notepad adds to `.env`.
- **Unzipping the state export**: right click, Extract All, and pick the repo folder so
  you get `cti-pipeline\out\bulletin-scan\...`, not `out\out\...`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `set CLAUDE_CODE_OAUTH_TOKEN` | `.env` is missing the token, or has quotes around it |
| Says it switched Opus to Sonnet | Known Max token tier bug; set `ANTHROPIC_MODEL=sonnet` or re-run `claude setup-token` |
| Everything reported as new | Step 4 was skipped; extract the state zip into `out/` and re-run |
| `splunk: cannot use ...` from the check | Splunk is not running, the address is wrong, or the token is wrong or expired. A certificate error means `SPLUNK_MCP_VERIFY_TLS` is not `false` |
| `unknown CLOUD=` | Old image; rebuild with `--build` |
