#!/usr/bin/env bash
# One entrypoint, all components.
#   COMPONENT       selects components/<name>/task.md
#   COMPANY         the company to run for (default genelabs): its brand, profile and notes
#                   come from config/companies/<COMPANY>/, or CTI_COMPANY_DIR when mounted
#   MODEL_BACKEND   bedrock | subscription  (which model runtime)
#   CLOUD           aws | azure | local     (where output is shipped; local keeps it in OUTPUT_DIR)
# Secrets arrive as ENV (Secrets Manager on AWS / Key Vault on Azure); the run
# scripts prefer env per-credential, so no vault is contacted. Do NOT set KEY_VAULT_URL.
set -euo pipefail
cd /app

: "${COMPONENT:?set COMPONENT (bulletin-scan|perimeter-scan|threat-hunting|reporting|program-console|documentation-sync)}"
: "${MODEL_BACKEND:=bedrock}"
: "${OUTPUT_DIR:=/app/out}"
# MODE only matters for the reporting component (weekly|quarterly); harmless elsewhere.
: "${MODE:=weekly}"
export MODE
mkdir -p "$OUTPUT_DIR"

# The company. Builders, the report renderer and the prompts all read CTI_COMPANY (or
# CTI_COMPANY_DIR, which a local run mounts and which wins). GeneLabs keeps the object
# store layout it had before companies existed; every other company gets its own prefix,
# so two companies never restore or overwrite each other's registers and dedup logs.
: "${COMPANY:=genelabs}"
[[ "$COMPANY" =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || { echo "COMPANY=$COMPANY is not a company slug"; exit 2; }
export CTI_COMPANY="$COMPANY"
if [ "$COMPANY" = "genelabs" ]; then STORE_PREFIX="${COMPONENT}"; else STORE_PREFIX="companies/${COMPANY}/${COMPONENT}"; fi

# program-console is a plain Python dashboard refresh. Starting a Claude session for it
# cost a full model run every hour and did nothing the script cannot, so it runs the
# script directly. The collector is not shipped in this sanitized build yet, so until it
# is, the job exits cleanly instead of paying for a session that can only fail.
if [ "$COMPONENT" = "program-console" ]; then
  if [ -x bin/refresh-console.sh ]; then
    exec bash bin/refresh-console.sh
  fi
  echo "[entrypoint] program-console: bin/refresh-console.sh not shipped in this image; nothing to do (no model call)"
  exit 0
fi

# --- Model backend selection -------------------------------------------------
# bedrock:      Claude on Amazon Bedrock. AWS creds come from the task role (no key).
#               ANTHROPIC_MODEL must be a Bedrock inference-profile id.
# subscription: Claude Code on a Pro/Max plan via a long-lived OAuth token
#               (from `claude setup-token`). Set ANTHROPIC_MODEL=opus to pin Opus.
# BUILD_MODEL:  model for the builder passes, which fill templates from a finished scan
#               and do not need the scan model. Defaults to Haiku 4.5 on either backend;
#               set BUILD_MODEL="$ANTHROPIC_MODEL" to build with the scan model again.
# REVIEW_MODEL: model for the reviewer pass, which checks the builders' documents against
#               their sources. That is judgement, so it defaults to the scan model.
case "$MODEL_BACKEND" in
  bedrock)
    : "${ANTHROPIC_MODEL:?set ANTHROPIC_MODEL to a Bedrock inference-profile id}"
    : "${AWS_REGION:=us-east-1}"
    export CLAUDE_CODE_USE_BEDROCK=1
    : "${BUILD_MODEL:=us.anthropic.claude-haiku-4-5-20251001-v1:0}"
    : "${REVIEW_MODEL:=$ANTHROPIC_MODEL}"
    echo "[entrypoint] model backend: Bedrock  model=$ANTHROPIC_MODEL region=$AWS_REGION"
    ;;
  subscription)
    : "${CLAUDE_CODE_OAUTH_TOKEN:?set CLAUDE_CODE_OAUTH_TOKEN (from 'claude setup-token') for subscription mode}"
    unset CLAUDE_CODE_USE_BEDROCK || true
    : "${BUILD_MODEL:=haiku}"
    # Empty means the plan's default model, the same one the scan uses.
    : "${REVIEW_MODEL:=${ANTHROPIC_MODEL:-}}"
    echo "[entrypoint] model backend: Claude subscription${ANTHROPIC_MODEL:+  model=$ANTHROPIC_MODEL}"
    ;;
  *) echo "unknown MODEL_BACKEND=$MODEL_BACKEND (use bedrock|subscription)"; exit 2 ;;
esac

CDIR="components/${COMPONENT}"
[ -d "$CDIR" ] || { echo "unknown COMPONENT=$COMPONENT"; exit 2; }

# Skills are resolved from core/ (/app/.claude is a symlink to it; CLAUDE_PROJECT_DIR too).
export CLAUDE_PROJECT_DIR=/app/core

# Restore prior state from the object store first, so the dedup log, registers, IDs
# and earlier deliverables are on disk and the run reports only new or changed items.
# (Azure restore via blob download-batch is a follow up; AWS is the POC target.)
export OUTPUT_DIR REPO_ROOT=/app
if [ "${CLOUD:-aws}" = "aws" ]; then
  : "${OUTPUT_BUCKET:?set OUTPUT_BUCKET}"
  echo "[entrypoint] restoring prior state from s3://${OUTPUT_BUCKET}/${STORE_PREFIX}/"
  aws s3 sync "s3://${OUTPUT_BUCKET}/${STORE_PREFIX}/" "$OUTPUT_DIR" --only-show-errors
fi

# Prompts: the component's task files with the company filled in. Rendered after the
# restore so a stale copy from the store is replaced, and kept with the state so each
# run's exact prompt can be read back. A broken profile or placeholder stops here,
# before anything is paid for.
PROMPTS="$OUTPUT_DIR/state/_work/prompts"
rm -rf "$PROMPTS"
python3 scripts/render_task.py "$COMPONENT" "$PROMPTS"
TASK="$PROMPTS/task.md"

# Output layout: every config/paths.json key resolves under OUTPUT_DIR and is created
# now, so a wrong path fails here rather than when a finished document is saved.
python3 scripts/resolve_paths.py
python3 scripts/update_state.py snapshot

# MCP servers: one stdio server per name in the component's enabled_servers. Keys are
# already in the environment, so the generated file carries no credential.
MCP_CONFIG=/app/.mcp.json
# Make a session wait for its servers before the first turn. By default it starts within
# seconds without them: on 28 December 2026 the Splunk bridge needed over 30 seconds on a
# busy machine and the session ran blind. It takes all three settings, and in tests the CLI
# still gave up on a server after about a minute.
export MCP_CONNECTION_NONBLOCKING=0
export MCP_CONNECT_TIMEOUT_MS="${MCP_CONNECT_TIMEOUT_MS:-120000}"
export MCP_TIMEOUT="${MCP_TIMEOUT:-120000}"
python3 deploy/gen_mcp_config.py --component "$COMPONENT" --repo /app --out "$MCP_CONFIG"

# run_claude LABEL [claude args...]: one headless session. JSON output carries the run's
# cost and turn count, so every session logs one [cost] line to CloudWatch and appends
# to state/cost-log.jsonl, which ships to the object store with the rest of the state.
# On the subscription backend the dollar figure is what the run would cost at API
# prices, not a bill. A failing session still fails the job, as before.
COST_LOG="$OUTPUT_DIR/state/cost-log.jsonl"
run_claude() {
  local label="$1"; shift
  local out rc=0
  out="$(mktemp)"
  claude --print --output-format json --permission-mode acceptEdits \
    --settings /app/core/.claude/settings.json \
    --mcp-config "$MCP_CONFIG" --strict-mcp-config "$@" > "$out" || rc=$?
  COMPONENT="$COMPONENT" MODE="$MODE" LABEL="$label" RC="$rc" \
    python3 deploy/log_cost.py "$out" "$COST_LOG" || true
  rm -f "$out"
  return "$rc"
}

# Network preflight: on 2026-11-18 a scheduled run started with no network, every feed
# failed, and the scan session spent four and a half minutes failing to reach the model.
# Check the model endpoint first, retrying briefly (a laptop waking from sleep needs a
# moment), and stop with one clear line if it stays unreachable. NET_PREFLIGHT=0 skips it.
net_preflight() {
  [ "${NET_PREFLIGHT:-1}" = "1" ] || return 0
  local host attempt
  if [ "$MODEL_BACKEND" = "bedrock" ]; then
    host="bedrock-runtime.${AWS_REGION}.amazonaws.com"
  else
    host="api.anthropic.com"
  fi
  for attempt in 1 2 3; do
    if python3 -c 'import socket, sys; socket.create_connection((sys.argv[1], 443), timeout=10).close()' "$host" 2>/dev/null; then
      return 0
    fi
    echo "[entrypoint] cannot reach $host (attempt $attempt of 3)"
    [ "$attempt" -lt 3 ] && sleep 30
  done
  echo "[entrypoint] no network to the model API; stopping before any session runs"
  exit 3
}
net_preflight

echo "[entrypoint] company=$COMPANY component=$COMPONENT mode=$MODE cloud=${CLOUD:-aws}"
# The reviewer checks only documents saved from here on, so a run reviews what it built.
RUN_STARTED="$(date +%s)"

# Feed digest: fetching the feeds and filtering them to the window needs no judgement, and
# doing it inside the scan session cost a turn per feed with the whole context re-read each
# time. Fetch them here instead; the scan reads one file. The old digest is removed first so
# a failed prefetch leaves nothing stale, and the scan then fetches the feeds itself.
# SKIP_SCAN=1 runs only the builder passes, to clear IDs an earlier scan already assigned
# without paying for a second scan of the same window.
if [ "${SKIP_SCAN:-0}" = "1" ]; then
  echo "[entrypoint] SKIP_SCAN=1: builder passes only"
else
  if [ "$COMPONENT" = "bulletin-scan" ]; then
    FEED_DIGEST="$OUTPUT_DIR/state/_work/feed-digest.md"
    rm -f "$FEED_DIGEST"
    python3 scripts/fetch_feeds.py --out "$FEED_DIGEST" \
      || echo "[entrypoint] feed prefetch failed; the scan will fetch the feeds itself"
  fi
  # --settings loads the repo allow/deny list explicitly: headless runs have no trust
  # dialog, and an untrusted workspace's .claude/settings.json permissions are ignored.
  run_claude scan \
    "Read ${TASK} and run it in full for today. The MODE environment variable is '${MODE}'. Write outputs under ${OUTPUT_DIR}. Report what you saved and where."
fi

# Builder passes: a single headless session will not carry a dozen documents, so the
# scan pass only assigns IDs in the dedup log and each builder pass (fresh context)
# turns a small batch of them into files, until nothing is pending or the cap is hit.
BUILD_TASK="$PROMPTS/task-build.md"
BUILD_FAILED=0
if [ -f "$BUILD_TASK" ]; then
  PENDING="$OUTPUT_DIR/state/_work/pending.json"
  # A .failed.md marker takes an item out of the batch for the rest of the run so it stops
  # consuming a slot in every pass. Clearing them here keeps that block to one run: today's
  # run always retries what yesterday's could not build.
  rm -f "$OUTPUT_DIR"/state/_work/*.failed.md 2>/dev/null || true
  # Two passes of four by default: whatever is left stays pending in the dedup log and
  # the next run builds it, so a low cap delays documents rather than losing them.
  for pass in $(seq 1 "${BUILD_PASSES:-2}"); do
    python3 scripts/pending_deliverables.py --batch "${BUILD_BATCH:-4}" --out "$PENDING" && rc=0 || rc=$?
    [ "$rc" -eq 0 ] || break     # 3 = nothing pending
    echo "[entrypoint] builder pass $pass model=$BUILD_MODEL"
    # A failed builder session must not abort the job: the scan's register and dedup log
    # are already written, and exiting here would skip finalize and the upload, losing a
    # paid scan. Stop building, ship what exists, and fail the job at the end instead.
    if ! run_claude "build-$pass" --model "$BUILD_MODEL" \
      "Read ${BUILD_TASK} and build every item listed in ${PENDING}. The output folder is ${OUTPUT_DIR}. Report one line per item."; then
      echo "[entrypoint] builder pass $pass failed; remaining items stay pending for the next run"
      BUILD_FAILED=1
      break
    fi
  done
fi

# Self check loop: the AI checks and corrects itself so April only reads the outcome.
# Each round a reviewer (a fresh session, no share in the builders' context, Edit and Write
# withheld) checks the documents against their sources, NVD, the house rules and the
# cti-analytic-standards skill and writes state/reviews/<ID>.json. Then self_check.py lints
# each one in code, records the round in state/guardrails/<ID>.json, and sends anything
# failing to a fix pass, which corrects and rebuilds it. A rebuilt document is newer than
# its review, so the next round's queue picks it up again. The loop ends when nothing fails
# or SELF_CHECK_ROUNDS (default 3) is spent; whatever still fails is marked needs-human
# with a one line reason. A reviewer or fixer failure stops the loop but not the job: the
# documents are built and still worth shipping. REVIEW=0 turns the loop off; REVIEW_ALL=1
# reviews older unreviewed documents too (REVIEW_BATCH at a time), e.g. with SKIP_SCAN=1.
# FIX_MODEL defaults to the reviewer's model, because fixing reasoning is judgement.
#
# In a component with task-questions.md each report also gets a blind check before its first
# review. After a fix, the next round checks only the sentences the fix changed, because a
# fix once copied a mistake of the reviewer's into a report and later reviews missed it.
# A reviewer who can see a report tends to agree with it, so one session turns the report
# into questions, a second answers them from the logs without the report, and
# blind_check.py compares the two. self_check.py sends the differences to the fix pass.
REVIEW_TASK="$PROMPTS/task-review.md"
FIX_TASK="$PROMPTS/task-fix.md"
blind_check() {
  # A folder outside the output, and OUTPUT_DIR unset for the answers, so that the session
  # answering the questions is never told where the report is.
  local round="$1" list="$OUTPUT_DIR/state/_work/blind.json" folder=/app/blind rc
  python3 scripts/blind_check.py pending --list "$REVIEW_LIST" --since "$RUN_STARTED" --out "$list" && rc=0 || rc=$?
  [ "$rc" -eq 3 ] && return 0   # nothing here is new since its check
  [ "$rc" -eq 0 ] || return 1
  rm -rf "$folder" "$OUTPUT_DIR/state/_work/questions" && mkdir -p "$folder" || return 1
  echo "[entrypoint] self check round $round: blind check"
  run_claude "question-$round" \
    "Read ${PROMPTS}/task-questions.md and write the questions for every document listed in ${list}. The output folder is ${OUTPUT_DIR}. Report one line per document." \
    ${REVIEW_MODEL:+--model "$REVIEW_MODEL"} --disallowedTools Edit Write mcp__splunk-mcp-server || return 1
  python3 scripts/blind_check.py prepare --list "$list" --dir "$folder" && rc=0 || rc=$?
  if [ "$rc" -eq 3 ]; then      # the changed sentences state no fact, so nothing to answer
    python3 scripts/blind_check.py compare --list "$list" --dir "$folder"
    return
  fi
  [ "$rc" -eq 0 ] || return 1
  cp "$PROMPTS/task-answers.md" "$folder/task.md" || return 1
  # A session that starts without Splunk cannot get it back, so a second one tries again.
  local attempt
  for attempt in 1 2; do
    (
      unset OUTPUT_DIR
      run_claude "answer-$round" \
        "Read ${folder}/task.md and answer the questions in every questions.json under ${folder} that has no answers.json beside it. Report one line per file." \
        ${REVIEW_MODEL:+--model "$REVIEW_MODEL"} --disallowedTools Edit Write WebSearch WebFetch
    ) || return 1
    python3 scripts/blind_check.py compare --list "$list" --dir "$folder" && return 0
    echo "[entrypoint] blind check: no answers from attempt $attempt of 2"
  done
  return 1
}

if [ -f "$REVIEW_TASK" ] && [ "${REVIEW:-1}" != "0" ]; then
  REVIEW_LIST="$OUTPUT_DIR/state/_work/review.json"
  FIX_LIST="$OUTPUT_DIR/state/_work/fix.json"
  ROUNDS="${SELF_CHECK_ROUNDS:-3}"
  : "${FIX_MODEL:=${REVIEW_MODEL:-}}"
  SINCE=(--since "$RUN_STARTED")
  [ "${REVIEW_ALL:-0}" = "1" ] && SINCE=()
  rm -rf "$OUTPUT_DIR/state/_work/fixes"
  for round in $(seq 1 "$ROUNDS"); do
    python3 scripts/review_queue.py "${SINCE[@]}" --batch "${REVIEW_BATCH:-6}" --out "$REVIEW_LIST" || break  # 3 = nothing to review
    if [ -f "$PROMPTS/task-questions.md" ] && ! blind_check "$round"; then
      echo "[entrypoint] blind check failed in round $round; unreviewed documents ship and REVIEW_ALL=1 reviews them later"
      break
    fi
    echo "[entrypoint] self check round $round of $ROUNDS: reviewer model=${REVIEW_MODEL:-plan default}"
    # The prompt comes first: --disallowedTools takes a list and would swallow it.
    if ! run_claude "review-$round" \
      "Read ${REVIEW_TASK} and review every document listed in ${REVIEW_LIST}. The output folder is ${OUTPUT_DIR}. Report one line per document." \
      ${REVIEW_MODEL:+--model "$REVIEW_MODEL"} --disallowedTools Edit Write; then
      echo "[entrypoint] reviewer failed in round $round; unreviewed documents ship and REVIEW_ALL=1 reviews them later"
      break
    fi
    python3 scripts/self_check.py record --round "$round" --max "$ROUNDS" \
      --list "$REVIEW_LIST" --out "$FIX_LIST" && rc=0 || rc=$?
    [ "$rc" -eq 3 ] && continue   # this batch passed; the next round reviews any backlog
    [ "$rc" -eq 0 ] || { echo "[entrypoint] self check record failed (exit $rc)"; break; }
    [ -f "$FIX_TASK" ] || break
    echo "[entrypoint] self check round $round: fix pass model=${FIX_MODEL:-plan default}"
    run_claude "fix-$round" ${FIX_MODEL:+--model "$FIX_MODEL"} \
      "Read ${FIX_TASK} and fix every item listed in ${FIX_LIST}. The output folder is ${OUTPUT_DIR}. Report one line per item." \
      || { echo "[entrypoint] fix pass failed in round $round; flagged documents go to April"; break; }
  done
  python3 scripts/self_check.py finalize
fi

# Reporting is the analysis layer only: Claude wrote analysis_result.json, and the
# deterministic renderer turns it into the branded .docx here (no model call).
if [ "$COMPONENT" = "reporting" ]; then
  ANALYSIS="${OUTPUT_DIR}/analysis_result.json"
  [ -f "$ANALYSIS" ] || { echo "[entrypoint] reporting: ${ANALYSIS} missing — analysis did not complete"; exit 4; }
  # Wording check from the cti-analytic-standards skill. It never blocks the render: a report
  # with a flagged sentence is still worth shipping, and the findings ship beside it.
  python core/tools/analytic_lint.py "$ANALYSIS" > "${OUTPUT_DIR}/analytic_lint.txt" \
    || echo "[entrypoint] analytic lint flagged wording; see ${OUTPUT_DIR}/analytic_lint.txt"
  echo "[entrypoint] rendering ${MODE} report from ${ANALYSIS}"
  python core/tools/reporting/render_report.py --mode "$MODE" \
    --analysis "$ANALYSIS" --out-dir "$OUTPUT_DIR"
fi

# Deterministic state: next IDs and a deliverables index from what is on disk, so the
# next run dedups correctly even if the model forgot to update its log.
python3 scripts/update_state.py finalize

# Ship output to the cloud's object store (a full copy: sync can skip a rewritten
# file whose size did not change, and losing a state update costs a whole run).
case "${CLOUD:-aws}" in
  aws)   : "${OUTPUT_BUCKET:?set OUTPUT_BUCKET}"
         aws s3 cp "$OUTPUT_DIR" "s3://${OUTPUT_BUCKET}/${STORE_PREFIX}/" --recursive --only-show-errors ;;
  azure) : "${STORAGE_ACCOUNT:?}" ; : "${OUTPUT_CONTAINER:?}"
         az login --identity --allow-no-subscriptions >/dev/null
         # GeneLabs uploads to the container root, as it always has; others to their prefix.
         DEST=()
         [ "$COMPANY" = "genelabs" ] || DEST=(--destination-path "$STORE_PREFIX")
         az storage blob upload-batch -d "$OUTPUT_CONTAINER" -s "$OUTPUT_DIR" ${DEST[@]+"${DEST[@]}"} \
            --account-name "$STORAGE_ACCOUNT" --auth-mode login --overwrite true ;;
  # local: OUTPUT_DIR is a folder mounted from your machine, so state already persists
  # between runs and nothing is restored or shipped. No cloud account is touched.
  local) echo "[entrypoint] CLOUD=local: output kept in ${OUTPUT_DIR}" ;;
  *) echo "unknown CLOUD=${CLOUD}"; exit 2 ;;
esac
echo "[entrypoint] done (cloud=${CLOUD:-aws})"
# Surface a builder failure only after the state is safe, so alerts still fire.
if [ "$BUILD_FAILED" -ne 0 ]; then
  echo "[entrypoint] exiting 3: a builder pass failed (see the [cost] line with is_error=True)"
  exit 3
fi
