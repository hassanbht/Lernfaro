#!/usr/bin/env bash
# Local CI-equivalent runner for the SmartTutor live acceptance suites.
#
# The suite list lives in exactly one place: scripts/e2e/live-suite-manifest.json.
# This script reads it through tests.e2e_fixtures.live_suites, so the runner, the
# machine-readable result and the GitHub Actions live job cannot disagree about
# which suites the gate runs.
#
#   scripts/e2e/run_live_acceptance.sh                 # all registered suites
#   scripts/e2e/run_live_acceptance.sh --all           # same, explicit
#   scripts/e2e/run_live_acceptance.sh --list          # registry as a table
#   scripts/e2e/run_live_acceptance.sh --validate      # fail on a broken registry
#   scripts/e2e/run_live_acceptance.sh --suite chat-practice   # one suite (subset)
#   scripts/e2e/run_live_acceptance.sh chat-practice   # positional = --suite
#   E2E_API_PORT=8431 E2E_WEB_PORT=3431 scripts/e2e/run_live_acceptance.sh
#
# Each suite gets its own isolated DEEPTUTOR_HOME, its own backend, and its own
# frontend, and is torn down afterwards: no suite may depend on data another
# suite produced, or on execution order.
#
# The frontend is a *prebuilt production server* by default. Next's dev server
# compiles a route on first request, and the client's transition to that route
# aborts while the compile is in flight — the login journey then sits on
# "Signing in…" forever in a fresh run. Building once removes that harness race
# entirely, which is also how the repository's existing web CI job serves the app.
# Set E2E_WEB_MODE=dev to use the dev server instead.
#
# Every execution writes $RUN_ROOT/live-acceptance-summary.json plus a Markdown
# summary (also appended to GITHUB_STEP_SUMMARY when GitHub provides it). A suite
# with no readable Playwright report is an infrastructure failure, never a pass.
# Retries are disabled: a retried-green test is recorded as a failure, and a real
# retry means re-running the gate as a new, recorded attempt.
#
# Requirements: the project's own interpreter (`.venv` by default) with
# `requirements/full.txt` installed, `web` dependencies installed from the
# lockfile, and Playwright's Chromium.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

usage() {
  cat <<'USAGE'
Usage: scripts/e2e/run_live_acceptance.sh [--all | --suite <id> ... | --list | --validate]

  --all              run every suite in scripts/e2e/live-suite-manifest.json (default)
  --suite <id>       run one registered suite; repeatable; marks the run as a subset
  --list             print the canonical registry and exit
  --validate         validate the registry and exit
  --help             print this message

Any other argument is treated as a suite id for backwards compatibility.
USAGE
}

if [[ -n "${PYTHON:-}" ]]; then
  PY="$PYTHON"
elif [[ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]]; then
  PY="$REPO_ROOT/.venv/Scripts/python.exe"
elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PY="$REPO_ROOT/.venv/bin/python"
else
  echo "No project interpreter found; create .venv and install requirements/full.txt" >&2
  exit 2
fi

SUITE_TOOL=("$PY" -m tests.e2e_fixtures.live_suites)

MODE="run"
SELECTED=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      SELECTED=()
      shift
      ;;
    --list)
      MODE="list"
      shift
      ;;
    --validate)
      MODE="validate"
      shift
      ;;
    --suite)
      if [[ $# -lt 2 ]]; then
        echo "--suite needs a suite id" >&2
        exit 2
      fi
      SELECTED+=("$2")
      shift 2
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      SELECTED+=("$1")
      shift
      ;;
  esac
done

case "$MODE" in
  list)
    "${SUITE_TOOL[@]}" list
    exit $?
    ;;
  validate)
    "${SUITE_TOOL[@]}" validate
    exit $?
    ;;
esac

# Read the registry once. Every loop below is derived from these rows; there is
# no second list of suite ids anywhere in this script.
ALL_ROWS=()
while IFS= read -r row; do
  [[ -n "$row" ]] && ALL_ROWS+=("$row")
done < <("${SUITE_TOOL[@]}" shell)

if [[ ${#ALL_ROWS[@]} -eq 0 ]]; then
  echo "The live-suite registry is empty; refusing to report a passing gate." >&2
  exit 2
fi

ROWS=()
MANDATORY_TOTAL=0
MANDATORY_SELECTED=0
for row in "${ALL_ROWS[@]}"; do
  IFS='|' read -r suite_id _suite_name suite_mandatory _target <<<"$row"
  [[ "$suite_mandatory" == "1" ]] && MANDATORY_TOTAL=$((MANDATORY_TOTAL + 1))
  if [[ ${#SELECTED[@]} -gt 0 ]]; then
    keep=0
    for want in "${SELECTED[@]}"; do
      [[ "$want" == "$suite_id" ]] && keep=1
    done
    [[ $keep -eq 1 ]] || continue
  fi
  ROWS+=("$row")
  [[ "$suite_mandatory" == "1" ]] && MANDATORY_SELECTED=$((MANDATORY_SELECTED + 1))
done

if [[ ${#ROWS[@]} -eq 0 ]]; then
  echo "No registered suite matches: ${SELECTED[*]:-<none>}" >&2
  "${SUITE_TOOL[@]}" list >&2 || true
  exit 2
fi

if [[ ${#SELECTED[@]} -gt 0 ]]; then
  for want in "${SELECTED[@]}"; do
    found=0
    for row in "${ALL_ROWS[@]}"; do
      IFS='|' read -r suite_id _ _ _ <<<"$row"
      [[ "$suite_id" == "$want" ]] && found=1
    done
    if [[ $found -eq 0 ]]; then
      echo "Unknown suite id: $want (see --list)" >&2
      exit 2
    fi
  done
fi

GATE="full"
if [[ $MANDATORY_SELECTED -ne $MANDATORY_TOTAL ]]; then
  GATE="subset"
fi

API_PORT="${E2E_API_PORT:-8331}"
WEB_PORT="${E2E_WEB_PORT:-3331}"
WEB_MODE="${E2E_WEB_MODE:-prod}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)-$$"
RUN_ROOT="${E2E_RUN_ROOT:-$REPO_ROOT/.tmp-e2e-homes/run-$STAMP}"
LOG_DIR="$RUN_ROOT/logs"
ROWS_FILE="$RUN_ROOT/suite-results.txt"
SUMMARY_JSON="$RUN_ROOT/live-acceptance-summary.json"
SUMMARY_MD="$RUN_ROOT/live-acceptance-summary.md"
mkdir -p "$RUN_ROOT/homes" "$LOG_DIR"
: >"$ROWS_FILE"

export E2E_TEST_ROOT="$RUN_ROOT/homes"
export AUTH_ENABLED=true
export DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
export DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake
export DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
RUN_STARTED_EPOCH="$(date +%s)"
EVIDENCE_DIR="${E2E_EVIDENCE_DIR:-$REPO_ROOT/docs-for-user/e2e-evidence/phase-4-41}"

BACKEND_PID=""
FRONTEND_PID=""
REPLACEMENT_PID_FILE=""
RESULT_JSON=""

stop_tree() {
  local pid="$1"
  [[ -n "$pid" ]] || return 0
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
      taskkill //PID "$pid" //T //F >/dev/null 2>&1 || kill "$pid" 2>/dev/null || true
      ;;
    *)
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      ;;
  esac
}

cleanup() {
  stop_tree "$FRONTEND_PID"
  stop_tree "$BACKEND_PID"
}
trap cleanup EXIT

port_in_use() {
  curl --silent --output /dev/null --max-time 1 "http://127.0.0.1:$1$2"
}

wait_for() {
  local url="$1" name="$2" log="$3"
  for _ in $(seq 1 240); do
    if curl --silent --fail --output /dev/null --max-time 2 "$url"; then
      return 0
    fi
    sleep 0.5
  done
  echo "FAILED: $name did not become ready at $url" >&2
  tail -40 "$log" >&2 || true
  return 1
}

wait_for_ports_free() {
  for _ in $(seq 1 40); do
    if ! port_in_use "$API_PORT" "/api/auth/status" && ! port_in_use "$WEB_PORT" "/login"; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}

build_frontend() {
  local log="$LOG_DIR/frontend-build.log"
  local stamp="$REPO_ROOT/web/.next/E2E_API_BASE"
  local expected="http://127.0.0.1:$API_PORT"
  local cached=""
  [[ -f "$stamp" ]] && cached="$(cat "$stamp")"
  # The client inlines NEXT_PUBLIC_API_BASE at build time and falls back to
  # 127.0.0.1:8001 when it is absent. Reusing a build made for another backend
  # port therefore ships a silently broken client, so the base used is stamped
  # next to BUILD_ID and a mismatch rebuilds instead of being reused.
  if [[ -f "$REPO_ROOT/web/.next/BUILD_ID" && "${E2E_FORCE_BUILD:-0}" != "1" && "$cached" == "$expected" ]]; then
    echo "=== reusing the existing frontend build (API base $expected) ==="
    return 0
  fi
  echo "=== building the frontend once for every suite (API base $expected, $WEB_MODE mode) ==="
  (
    cd "$REPO_ROOT/web"
    NEXT_PUBLIC_API_BASE="$expected" npm run build
  ) >"$log" 2>&1 || {
    echo "Frontend build failed; see $log" >&2
    tail -40 "$log" >&2
    exit 1
  }
  printf '%s' "$expected" >"$stamp"
}

start_services() {
  local home="$1" api_log="$2" web_log="$3"
  mkdir -p "$home"

  (
    cd "$REPO_ROOT"
    exec env DEEPTUTOR_HOME="$home" "$PY" -m uvicorn deeptutor.api.main:app \
      --host 127.0.0.1 --port "$API_PORT"
  ) >"$api_log" 2>&1 &
  BACKEND_PID=$!
  wait_for "http://127.0.0.1:$API_PORT/api/auth/status" "backend" "$api_log"
  # Under MSYS the background job's `$!` is the shell wrapper, not the native
  # python.exe that actually owns the port. The restart spec has to stop the
  # real server, so resolve the listener after readiness and export that pid;
  # the wrapper stays as the fallback if the lookup is unavailable.
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*)
      listener_pid="$(powershell.exe -NoProfile -Command \
        "(Get-NetTCPConnection -LocalPort $API_PORT -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess)" \
        2>/dev/null | tr -d '\r' | tr -d '[:space:]')" || listener_pid=""
      if [[ "$listener_pid" =~ ^[0-9]+$ ]]; then
        BACKEND_PID="$listener_pid"
        echo "=== backend listener pid $BACKEND_PID on port $API_PORT ==="
      fi
      ;;
  esac

  if [[ "$WEB_MODE" == "dev" ]]; then
    (
      cd "$REPO_ROOT/web"
      exec env NEXT_PUBLIC_API_BASE="http://127.0.0.1:$API_PORT" NEXT_PUBLIC_AUTH_ENABLED=true \
        node node_modules/next/dist/bin/next dev --hostname 127.0.0.1 --port "$WEB_PORT"
    ) >"$web_log" 2>&1 &
  else
    (
      cd "$REPO_ROOT/web"
      exec env NEXT_PUBLIC_API_BASE="http://127.0.0.1:$API_PORT" NEXT_PUBLIC_AUTH_ENABLED=true \
        node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port "$WEB_PORT"
    ) >"$web_log" 2>&1 &
  fi
  FRONTEND_PID=$!
  wait_for "http://127.0.0.1:$WEB_PORT/login" "frontend" "$web_log"
}

if [[ "$WEB_MODE" != "dev" ]]; then
  build_frontend
fi

echo "=== gate: $GATE (${#ROWS[@]} suite(s), $MANDATORY_SELECTED mandatory) ==="

FAILED=0
for row in "${ROWS[@]}"; do
  IFS='|' read -r suite suite_name mandatory pw_target <<<"$row"

  if port_in_use "$API_PORT" "/api/auth/status" || port_in_use "$WEB_PORT" "/login"; then
    echo "Ports $API_PORT/$WEB_PORT are already serving; stop those services first." >&2
    exit 2
  fi

  home="$RUN_ROOT/homes/$suite"
  api_log="$LOG_DIR/$suite-backend.log"
  web_log="$LOG_DIR/$suite-frontend.log"
  test_log="$LOG_DIR/$suite-playwright.log"
  RESULT_JSON="$LOG_DIR/$suite-playwright.json"
  rm -f "$RESULT_JSON"
  echo "=== $suite ($suite_name): fresh home $home ==="

  start_ts=$(date +%s)
  status=0
  if ! start_services "$home" "$api_log" "$web_log"; then
    status=99
    echo "--- $suite could not start its services (exit 99) ---" >&2
  else
    # A suite that restarts the backend records the replacement process here; the
    # runner is what stops it, so no test can leak a service or a port.
    REPLACEMENT_PID_FILE="$LOG_DIR/$suite-backend-replacement.pid"
    rm -f "$REPLACEMENT_PID_FILE"

    (
      cd "$REPO_ROOT/web"
      DEEPTUTOR_HOME="$home" \
      E2E_TEST_ROOT="$E2E_TEST_ROOT" \
      PYTHON="$PY" \
      E2E_LIVE_API="http://127.0.0.1:$API_PORT" \
      E2E_LIVE_WEB="http://127.0.0.1:$WEB_PORT" \
      WEB_BASE_URL="http://127.0.0.1:$WEB_PORT" \
      E2E_BACKEND_PID="$BACKEND_PID" \
      E2E_BACKEND_PID_FILE="$REPLACEMENT_PID_FILE" \
      E2E_EVIDENCE_DIR="$EVIDENCE_DIR" \
      PLAYWRIGHT_JSON_OUTPUT_NAME="$RESULT_JSON" \
        npx playwright test $pw_target --reporter=list,json --retries=0 \
        >"$test_log" 2>&1
    ) || status=$?
  fi
  duration=$(( $(date +%s) - start_ts ))

  if [[ -f "$REPLACEMENT_PID_FILE" ]]; then
    echo "=== stopping the backend replacement $suite started (pid $(cat "$REPLACEMENT_PID_FILE")) ==="
    stop_tree "$(cat "$REPLACEMENT_PID_FILE")"
    rm -f "$REPLACEMENT_PID_FILE"
  fi
  REPLACEMENT_PID_FILE=""

  stop_tree "$FRONTEND_PID"; FRONTEND_PID=""
  stop_tree "$BACKEND_PID"; BACKEND_PID=""
  if ! wait_for_ports_free; then
    echo "Ports $API_PORT/$WEB_PORT are still serving after $suite stopped; refusing to continue." >&2
    exit 2
  fi

  printf '%s|%s|%s|%s|%s|%s|%s\n' \
    "$suite" "$mandatory" "$status" "$duration" "$test_log" "$RESULT_JSON" "$EVIDENCE_DIR" \
    >>"$ROWS_FILE"

  if [[ $status -ne 0 ]]; then
    FAILED=1
    echo "--- $suite FAILED (exit $status) ---" >&2
    tail -40 "$test_log" >&2 || true
  else
    echo "--- $suite PASSED in ${duration}s ---"
  fi
done

TOTAL_DURATION=$(( $(date +%s) - RUN_STARTED_EPOCH ))
FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
PW_VERSION="$(node -e "console.log(require('./web/node_modules/@playwright/test/package.json').version)" 2>/dev/null || echo unknown)"
PY_VERSION="$("$PY" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo unknown)"

REPORT_STATUS=0
"${SUITE_TOOL[@]}" report \
  --rows "$ROWS_FILE" \
  --out "$SUMMARY_JSON" \
  --markdown "$SUMMARY_MD" \
  --gate "$GATE" \
  --run-id "$STAMP" \
  --started-at "$STARTED_AT" \
  --finished-at "$FINISHED_AT" \
  --duration "$TOTAL_DURATION" \
  --platform "$(uname -s) $(uname -r)" \
  --python "$PY_VERSION" \
  --node "$(node -v 2>/dev/null || echo unknown)" \
  --playwright "$PW_VERSION" \
  --backend-url "http://127.0.0.1:$API_PORT" \
  --frontend-url "http://127.0.0.1:$WEB_PORT" || REPORT_STATUS=$?

echo
if [[ -f "$SUMMARY_MD" ]]; then
  echo
  cat "$SUMMARY_MD"
fi
if [[ -n "${GITHUB_STEP_SUMMARY:-}" && -f "$SUMMARY_MD" ]]; then
  cat "$SUMMARY_MD" >>"$GITHUB_STEP_SUMMARY"
  echo "Worker summary written to GITHUB_STEP_SUMMARY"
fi

echo "Result JSON: $SUMMARY_JSON"
echo "Run root: $RUN_ROOT"

if [[ $REPORT_STATUS -ne 0 || $FAILED -ne 0 ]]; then
  if [[ "$GATE" == "subset" ]]; then
    echo "Subset run failed; this is not the six-suite gate." >&2
  else
    echo "Live acceptance gate FAILED." >&2
  fi
  exit 1
fi

if [[ "$GATE" == "subset" ]]; then
  echo "Subset run passed (not evidence for the six-suite gate)."
else
  echo "All ${MANDATORY_TOTAL} mandatory live suites passed."
fi
