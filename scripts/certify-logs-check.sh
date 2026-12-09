#!/usr/bin/env bash
# ==============================================================================
# Certify's logs on their volume: PASS or FAIL per check, on a running stack. Run from the repository root.
# ==============================================================================
# Part A, any stack (dev included); it issues nothing:
#   1. fetches one status list through Certify; a new application-log line and a new access-log line for it land in
#      the files on the certify-logs volume;
#   2. recreates Certify (docker compose up -d --no-deps --force-recreate certify) and waits until it answers;
#   3. fetches again: new lines land in the same files, and the first fetch's lines are still there;
#   4. /actuator/logfile and /actuator/loggers aren't served (404), and /actuator/health is. Certify asks for
#      authentication on its actuator even from inside its container, wrapped in an HTTP 200, so "served" means that
#      answer or UP, never a 404.
# Part B, with --issue: the local ait stack only, after scripts/mimoto-up.sh. Made-up students only.
#   1. issues one transcript through the Wallet's Mimoto, as the print check does, then revokes and restores it with
#      the call the Portal makes to Certify;
#   2. the new LedgerUtils tokenSub line holds the test student's username (the stand-in realm's sub);
#   3. the new "claimed index" line names the status list and index the new ledger row holds;
#   4. exactly two new access lines are "POST /v1/certify/credentials/status ".
# Only lines stamped after the check's start count, so lines from earlier runs can't make it pass. Retention (90 days,
# 1GB) isn't checked: Logback reports nothing about its rolling policy.
# The files hold student data: the check prints file names, counts and codes, never a logged line.
#
# Usage:
#   ./scripts/certify-logs-check.sh            part A
#   ./scripts/certify-logs-check.sh --issue    parts A and B
# ==============================================================================
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

env_value() { { grep -E "^$1=" .env || true; } | tail -1 | cut -d= -f2- | tr -d '\r"'; }
[ -f .env ] || { echo "FAIL setup: no .env: bring the stack up first (scripts/deploy.sh)" >&2; exit 1; }
for key in INSTALLATION COMPOSE_PROJECT_NAME COMPOSE_FILE CERTIFY_PUBLIC_BASE_URL; do
  [ -n "$(env_value "$key")" ] || { echo "FAIL setup: $key is not set in .env" >&2; exit 1; }
done
ISSUE=0
case "${1:-}" in --issue) ISSUE=1 ;; "") ;; *) echo "usage: $0 [--issue]" >&2; exit 2 ;; esac
INSTALLATION=$(env_value INSTALLATION)
CERTIFY=$(env_value CERTIFY_PUBLIC_BASE_URL); CERTIFY=${CERTIFY%/}
API=$CERTIFY/v1/certify
VOLUME=$(env_value COMPOSE_PROJECT_NAME)_certify-logs_$INSTALLATION
LOG_DIR=/var/log/certify  # certify-default.properties and compose.certify.yaml
compose() { COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(env_value COMPOSE_FILE)" docker compose "$@"; }

FAILED=0
pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILED=1; }
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

certify_container() { compose ps -q certify; }
# The volume's files, copied out through a container that mounts the volume by name, not through Certify's mount.
snapshot() {  # snapshot <dir>
  rm -rf "$1"; mkdir -p "$1"
  docker run --rm -v "$VOLUME:/logs:ro" --entrypoint tar "$(docker inspect -f '{{.Image}}' "$(certify_container)")" \
    -C /logs -cf - . | tar -C "$1" -xf -
}
# The lines of one log stamped after MARK, as "<file>\t<line>": app (certify.log) or access (access_log.*).
new_lines() {  # new_lines <dir> <app|access>
  python3 - "$1" "$2" "$MARK" <<'PY'
import re, sys
from datetime import datetime
from pathlib import Path
folder, kind, mark = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
if kind == "app":   # Spring Boot's pattern: 2026-12-09T05:45:34.304Z
    files, stamp = ["certify.log"], re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)"), None
else:               # Tomcat's common pattern: [09/Dec/2026:05:45:34 +0000]
    files, stamp = sorted(p.name for p in folder.glob("access_log*")), re.compile(r"\[(\d\d/\w{3}/\d{4}:\d\d:\d\d:\d\d) ([+-]\d{4})\]")
for name in files:
    path = folder / name
    if not path.is_file():
        continue
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = stamp.search(line)
        if not m:
            continue  # a continuation line (a stack trace) has no time of its own
        if kind == "app":
            when = datetime.fromisoformat(m.group(1) + m.group(2).replace("Z", "+00:00"))
        else:
            when = datetime.strptime(m.group(1) + " " + m.group(2), "%d/%b/%Y:%H:%M:%S %z")
        if when.timestamp() > mark:
            print(f"{name}\t{line}")
PY
}
count() { grep -c -F -- "$1" "$2" || true; }  # count <fixed text> <file>
files_of() { cut -f1 "$1" | sort -u | tr '\n' ' '; }
take() {  # take <n>: snapshot n, and its new application-log and access-log lines in $WORK/app<n> and $WORK/access<n>
  snapshot "$WORK/s$1"; new_lines "$WORK/s$1" app > "$WORK/app$1"; new_lines "$WORK/s$1" access > "$WORK/access$1"
}

wait_certify() {  # Certify answers its issuer metadata: it is up. Health can't tell, as it asks for authentication.
  local i
  for i in $(seq 1 60); do
    curl -sf -o /dev/null --max-time 5 "$CERTIFY/.well-known/openid-credential-issuer" && return 0
    sleep 5
  done
  return 1
}

# --- Setup: Certify is up and its log folder is the named volume ---------------------------------------------------
wait_certify || { echo "FAIL setup: Certify doesn't answer $CERTIFY/.well-known/openid-credential-issuer" >&2; exit 1; }
MOUNT=$(docker inspect -f "{{range .Mounts}}{{if eq .Destination \"$LOG_DIR\"}}{{.Type}} {{.Name}}{{end}}{{end}}" "$(certify_container)")
if [[ $MOUNT == "volume $VOLUME" ]]; then
  pass "setup: Certify's $LOG_DIR is the volume $VOLUME"
else
  echo "FAIL setup: Certify's $LOG_DIR is '${MOUNT:-not mounted}', not the volume $VOLUME" >&2; exit 1
fi
# The start marker, from Certify's own clock, which stamps the lines: a line counts when its time is after this second.
# The check waits out the second it started in.
MARK=$(docker exec "$(certify_container)" date -u +%s)
sleep 1.1
echo "start marker: $(date -u -d "@$MARK" +%Y-%m-%dT%H:%M:%SZ) (Certify's clock); only lines stamped after it count"

# --- Part A -------------------------------------------------------------------------------------------------------
# A status list by an ID made for this run. Certify holds no such list, and a fresh stack holds none at all until the
# first issue, but every status-list GET writes the same INFO line and access line, and this ID makes them this run's.
# Certify answers 200 with an error body for a list it doesn't hold.
STATUS_LIST=certify-logs-check-$MARK
APP_LINE="Processing status list credential request for ID: $STATUS_LIST"
STATUS_GET="\"GET /v1/certify/credentials/status-list/$STATUS_LIST HTTP/1.1\" 200"
fetch_status_list() {  # fetch_status_list <label>
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$API/credentials/status-list/$STATUS_LIST" || true)
  [[ $code == 200 ]] && pass "A $1: GET status list answered 200" || fail "A $1: GET status list answered $code"
}

fetch_status_list "1 (before the recreate)"
sleep 2
take 1
n_app=$(count "$APP_LINE" "$WORK/app1"); n_access=$(count "$STATUS_GET" "$WORK/access1")
[[ $n_app -ge 1 ]] && pass "A 1: $n_app new application-log line(s) for the fetch in $(files_of "$WORK/app1")" \
  || fail "A 1: no new application-log line for the fetch ($(wc -l < "$WORK/app1") new lines in all)"
[[ $n_access -ge 1 ]] && pass "A 1: $n_access new access-log line(s) for the fetch in $(files_of "$WORK/access1")" \
  || fail "A 1: no new access-log line for the fetch ($(wc -l < "$WORK/access1") new lines in all)"

OLD=$(certify_container)
compose up -d --no-deps --force-recreate certify >/dev/null 2>&1 || fail "A 2: docker compose couldn't recreate certify"
[[ $(certify_container) != "$OLD" ]] || fail "A 2: certify is still the same container after the recreate"
if wait_certify && [[ -n $(certify_container) ]]; then pass "A 2: Certify recreated and answering"
else fail "A 2: Certify doesn't answer after the recreate"; echo "certify logs check: FAIL"; exit 1; fi

fetch_status_list "3 (after the recreate)"
sleep 2
take 2
[[ $(count "$APP_LINE" "$WORK/app2") -gt $n_app ]] && pass "A 3: a new application-log line for the second fetch" \
  || fail "A 3: no new application-log line for the second fetch"
[[ $(count "$STATUS_GET" "$WORK/access2") -gt $n_access ]] && pass "A 3: a new access-log line for the second fetch" \
  || fail "A 3: no new access-log line for the second fetch"
[[ -s $WORK/app1 && $(files_of "$WORK/app2") == "$(files_of "$WORK/app1")" ]] \
  && pass "A 3: the application log is still $(files_of "$WORK/app2")" \
  || fail "A 3: the application log's new lines were in '$(files_of "$WORK/app1")', now in '$(files_of "$WORK/app2")'"
[[ -s $WORK/access1 && $(files_of "$WORK/access2") == "$(files_of "$WORK/access1")" ]] \
  && pass "A 3: the access log is still $(files_of "$WORK/access2")" \
  || fail "A 3: the access log's new lines were in '$(files_of "$WORK/access1")', now in '$(files_of "$WORK/access2")'"
# Every line of the first snapshot is still in the second, in the same file: the recreate kept the files.
if python3 - "$WORK/app1" "$WORK/app2" "$WORK/access1" "$WORK/access2" <<'PY'
import sys
a1, a2, c1, c2 = (open(p, encoding="utf-8").read().splitlines() for p in sys.argv[1:])
sys.exit(0 if set(a1) <= set(a2) and set(c1) <= set(c2) else 1)
PY
then pass "A 3: the lines from before the recreate are still there"; else fail "A 3: lines from before the recreate are gone"; fi

for endpoint in logfile loggers; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$API/actuator/$endpoint" || true)
  [[ $code == 404 ]] && pass "A 4: /actuator/$endpoint isn't served (404)" || fail "A 4: /actuator/$endpoint answered $code"
done
health=$(curl -s -w ' %{http_code}' --max-time 10 "$API/actuator/health" || true)
if [[ $health == *'"status":"UP"'*' 200' || $health == *'Full authentication is required'*' 200' ]]; then
  pass "A 4: /actuator/health is served (UP, or Certify's request for authentication)"
else
  fail "A 4: /actuator/health answered ${health##* }"
fi

# --- Part B -------------------------------------------------------------------------------------------------------
if [[ $ISSUE == 1 ]]; then
  IMAGE_TAG=$(env_value IMAGE_TAG)
  [ -n "$IMAGE_TAG" ] || { echo "FAIL setup: IMAGE_TAG is not set in .env" >&2; exit 1; }
  INST=deploy/$INSTALLATION
  # In the ait-vc image, with this checkout's print check and Portal client: one issue through Mimoto as the print
  # check signs in and downloads, then the Portal's revoke call and the same call with status false (the restore).
  # It prints one JSON line: the student and the new ledger row's status-list entry; any failure exits it non-zero.
  docker run --rm -i --user "$(id -u):$(id -g)" \
    --add-host auth.localhost:host-gateway --add-host issuer.localhost:host-gateway \
    --add-host adapter.localhost:host-gateway --add-host mimoto.localhost:host-gateway \
    -e CERTIFY_BASE_URL=http://issuer.localhost/v1/certify -e CERTIFY_DID_URL=http://issuer.localhost/.well-known/did.json \
    -v "$PWD/src/tools:/check:ro" -v "$PWD/src/portal:/app/src/portal:ro" \
    -v "$PWD/$INST/smoke.json:/installation/smoke.json:ro" \
    -v "$PWD/$INST/mock/keycloak-realm.json:/installation/mock/keycloak-realm.json:ro" \
    -v "$PWD/$INST/vcga/issuers.json:/installation/vcga/issuers.json:ro" \
    "ghcr.io/mosip-asia/ait-vc:$IMAGE_TAG" python - > "$WORK/issue.json" <<'PY' || fail "B 1: issue, revoke and restore didn't run"
import json, sys
from pathlib import Path
sys.path.insert(0, "/check")
import httpx
import print_check as pc
from portal import certify_client

ctx = pc.context(Path("/installation"), None)
registration_no = httpx.get(f"{pc.ADAPTER}/student/{ctx['student']}/transcript", timeout=10.0).json()["registrationNo"]
before = {r["credentialId"] for r in certify_client.list_credentials(registration_no)}
try:
    code, verifier = pc.sign_in(ctx["auth_server"], ctx["client_id"], ctx["redirect_uri"], ctx["scope"],
                                ctx["student"], ctx["password"])
    pc.download(ctx["issuer_id"], ctx["credential"], ctx["redirect_uri"], code, verifier)
except pc.StepFailed as e:
    sys.exit(f"issue failed: {e}")
new = [r for r in certify_client.list_credentials(registration_no) if r["credentialId"] not in before]
if len(new) != 1:
    sys.exit(f"expected one new ledger row, found {len(new)}")
row = new[0]
certify_client.revoke_credential(row)  # raises on an HTTP error
restore = httpx.post(f"{certify_client.CERTIFY_BASE_URL}/credentials/status", timeout=10.0, json={
    "credentialId": row["credentialId"], "status": False,
    "credentialStatus": {"id": row["statusListCredentialUrl"], "type": "BitstringStatusListEntry",
                         "statusPurpose": row["statusPurpose"], "statusListIndex": row["statusListIndex"],
                         "statusListCredential": row["statusListCredentialUrl"]}})
restore.raise_for_status()
# Certify answers 200 to most failed calls too, so this says only that both calls were answered without an HTTP error.
print(json.dumps({"student": ctx["student"], "list": row["statusListCredentialUrl"], "index": row["statusListIndex"]}))
PY
  if [[ -s $WORK/issue.json ]]; then
    read -r STUDENT LIST INDEX < <(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(d['student'], d['list'], d['index'])" "$WORK/issue.json") || true
    pass "B 1: issued one transcript to $STUDENT through Mimoto; sent the revoke and the restore (no HTTP error)"
    sleep 2
    take 3
    n=$(count "Added processed value '$STUDENT' to indexed attributes under key 'tokenSub'" "$WORK/app3")
    [[ $n == 1 ]] && pass "B 2: one new LedgerUtils tokenSub line holds $STUDENT" \
      || fail "B 2: $n new LedgerUtils tokenSub lines hold $STUDENT, not 1"
    n=$(count "Successfully claimed index $INDEX for status list: $LIST" "$WORK/app3")
    [[ $n == 1 ]] && pass "B 3: one new claimed-index line names the new ledger row's list and index $INDEX" \
      || fail "B 3: $n new claimed-index lines name the new ledger row's list and index $INDEX, not 1"
    n=$(count "POST /v1/certify/credentials/status " "$WORK/access3")
    [[ $n == 2 ]] && pass "B 4: two new access lines for POST /v1/certify/credentials/status" \
      || fail "B 4: $n new access lines for POST /v1/certify/credentials/status, not 2"
  fi
fi

if [[ $FAILED == 0 ]]; then echo "certify logs check: PASS"; else echo "certify logs check: FAIL"; exit 1; fi
