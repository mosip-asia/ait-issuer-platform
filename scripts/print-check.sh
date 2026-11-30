#!/usr/bin/env bash
# ==============================================================================
# Print a made-up credential from the Wallet through the local Mimoto, and check the PDF. Local only.
# ==============================================================================
# Run from the repository root after scripts/mimoto-up.sh. It runs src/tools/print_check.py in the ait-vc image,
# which reaches Keycloak, Certify, the VDR, the mock Adapter and Mimoto through Traefik by their *.localhost names.
# It prints with the credential's version folder on the VDR (deploy/<installation>/vdr/templates/<credential
# configuration id>/v1/) as it is, swapped for a manifest naming tests/fixtures/print-check-template.html and a made-up
# Background, taken away, and put back byte for byte. The PDFs are kept in a temporary folder the output names.
# A run killed part way leaves the folder swapped or gone: the next run puts it back before anything else, from the
# copy kept in deploy/<installation>/print-check-kept/. It can't tell what you changed in the folder in between, so it
# first moves what it finds there to deploy/<installation>/print-check-saved/<credential configuration id>-<n>/, says
# so, and never touches that again.
# For the prints it publishes a test copy of the credential files to the local stack only (template-sync, then Certify
# restarts), and on exit puts the committed files back (below). A credential issued in between carries the copy's
# edits; the committed files are never changed.
#
# Usage:
#   ./scripts/print-check.sh [student]     a made-up student of the stand-in realm; default: smoke.json's eligible
# ==============================================================================
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

env_value() { { grep -E "^$1=" .env || true; } | tail -1 | cut -d= -f2- | tr -d '\r"'; }  # a missing key is empty, not an exit
[ -f .env ] || { echo "No .env: bring the regular stack up first (scripts/deploy.sh)." >&2; exit 1; }
for key in INSTALLATION COMPOSE_FILE; do
  [ -n "$(env_value "$key")" ] || { echo "FAIL setup: $key is not set in .env: see .env.example." >&2; exit 1; }
done
INSTALLATION=$(env_value INSTALLATION)
IMAGE_TAG=$(env_value IMAGE_TAG)
INST=deploy/$INSTALLATION

# One print check at a time in this checkout, from here to the end of finish: a second one would end the first one's
# container and put back a folder the first is still using. The lock is on descriptor 9 of this shell and nothing else
# (every command that can take its time is started with 9 closed), so it is free once the script is gone, SIGKILL
# included, though its container may run on: then the next run must get past here and put the folder back.
# Through Python because not every host has flock(1). The file (git-ignored, not under vdr/) is never deleted: a lock
# on a deleted file would keep nobody out.
exec 9>>.print-check.lock
python3 -c "
import fcntl, sys
try: fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError: sys.exit('FAIL setup: another print check is running in this checkout: wait until it ends')"

OUT=$(mktemp -d)
CERTIFY=http://issuer.localhost
IMAGE=ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest}
# The Thai font the test template loads through @font-face. It is TLWG's Loma, freely licensed (GPL-2+ with a font
# exception; the package's copyright file is kept next to the font for the run), taken from Debian's
# fonts-tlwg-loma-ttf at run time, so no font is committed. It lives in a git-ignored folder of the VDR's templates
# and is removed afterwards. src/tools/print_check.py's FONT_NAME and the test template name this font.
FONT_DIR=$INST/vdr/templates/print-check
# The version folder's copy while it is swapped (src/tools/version_folder.py): not under vdr/, which the VDR serves, nor
# in FONT_DIR, which finish deletes before anything has been put back. Git-ignored.
KEPT=$INST/print-check-kept
# The check's container, by name: after a SIGKILL of this script it runs on, and would change the folder while or after
# the next run puts it back.
CONTAINER=print-check-$INSTALLATION
PUBLISHED=0
# A made-up Thai text for the transcript's notes claim. It goes into the published copy of the credential file only
# (below), so Certify signs it and Mimoto prints it, and no shared demo data carries Thai.
THAI_NOTE='ทดสอบภาษาไทย (made-up)'

# The stack's own Compose files, as mimoto-up.sh names them, plus the overlay so Compose knows Mimoto too.
compose() { COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(env_value COMPOSE_FILE):compose.mimoto.yaml" docker compose "$@"; }
quiet() {  # run a command, showing its output only when it fails
  local output
  output=$(exec 9>&-; "$@" 2>&1) || { echo "$output" >&2; return 1; }
}
wait_certify() {
  local i
  for i in $(seq 1 60); do
    curl -sf -o /dev/null --max-time 5 "$CERTIFY/.well-known/openid-credential-issuer" 9>&- && return 0
    sleep 5 9>&-
  done
  echo "print-check: Certify didn't answer within 300s" >&2; return 1
}
# The command that puts the committed credential files back into Certify, as printed when restore() fails.
RESTORE_COMMAND="COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE=$(env_value COMPOSE_FILE):compose.mimoto.yaml docker compose up -d --force-recreate template-sync certify"
restore() {  # the committed credential files back into Certify; fails when it can't
  [[ $PUBLISHED == 1 ]] || return 0
  PUBLISHED=0
  if quiet compose up -d --force-recreate template-sync certify && wait_certify; then
    echo "restored the committed credential file in Certify"
  else
    echo "print-check: Certify may still hold the test copy of the credential file. From the repository root, run:" >&2
    echo "  $RESTORE_COMMAND" >&2
    return 1
  fi
}
put_back() {  # the version folder as it was before this run; with a folder to save in, before an earlier one killed
  mkdir -p "$KEPT" \
    && quiet docker rm -f "$CONTAINER" \
    && python3 src/tools/version_folder.py "$INST/vdr/templates" "$CREDENTIAL" "$KEPT" "$@" 9>&- \
    && rmdir "$KEPT" && return 0
  echo "print-check: couldn't put the version folder $CREDENTIAL back; its copy is in $KEPT" >&2; return 1
}
TEST_CREDENTIALS=""
finish() {  # the exit status stays the check's own, or becomes 1 when a restore failed
  local rc=$?
  put_back || [ "$rc" -ne 0 ] || rc=1
  rm -rf "$FONT_DIR"
  restore || [ "$rc" -ne 0 ] || rc=1
  [[ -z $TEST_CREDENTIALS ]] || rm -rf "$TEST_CREDENTIALS"
  exit "$rc"
}
CREDENTIAL=$(python3 -c "import json,sys; print(next(e['credentialConfig'] for e in json.load(open(sys.argv[1])) if e.get('printCheck')))" "$INST/smoke.json") \
  || { echo "FAIL setup: $INST/smoke.json marks no entry with printCheck" >&2; exit 1; }
put_back "$INST/print-check-saved"
trap finish EXIT
trap 'exit 130' INT TERM

# The check publishes a copy of the credential files for the run, and finish puts them back as git has them: the
# transcript's notes claim becomes a made-up Thai text (vc_template.credentialSubject.notes).
certify_knows_credential() {  # succeeds when Certify's metadata lists the credential (it is up and knows the id)
  curl -sf "$CERTIFY/.well-known/openid-credential-issuer" 9>&- | python3 -c "
import json,sys
json.load(sys.stdin)['credential_configurations_supported'][sys.argv[1]]" "$CREDENTIAL" 9>&-
}
test_credentials() {
  [[ -z $TEST_CREDENTIALS ]] || return 0
  TEST_CREDENTIALS=$(mktemp -d)
  cp "$INST"/certify/credentials/*.json "$TEST_CREDENTIALS"/
  chmod -R a+rX "$TEST_CREDENTIALS"
}
set_thai_note() {  # the copy's notes claim: a literal in place of ${notes}, so the Adapter's data is untouched
  python3 -c "
import json,sys
p=sys.argv[1]+'/'+sys.argv[2]+'.json'
c=json.load(open(p,encoding='utf-8'))
c['vc_template']['credentialSubject']['notes']=sys.argv[3]
json.dump(c,open(p,'w',encoding='utf-8'),indent=2,ensure_ascii=False)" "$TEST_CREDENTIALS" "$CREDENTIAL" "$THAI_NOTE"
}
publish_test_credentials() {
  PUBLISHED=1
  quiet compose run --rm -T -e CREDENTIALS_DIR=/test-credentials -v "$TEST_CREDENTIALS:/test-credentials:ro" template-sync
  quiet compose restart certify
  wait_certify
}
# Stop before anything is published when Certify is down or doesn't know the credential id.
certify_knows_credential || { echo "FAIL setup: couldn't read $CREDENTIAL from Certify's metadata at $CERTIFY: is the stack up?" >&2; exit 1; }
test_credentials
set_thai_note
publish_test_credentials
echo "published a test copy of $CREDENTIAL with a Thai notes claim (restored afterwards)"

# The font, from the Debian package inside the ait-vc image's own base.
mkdir -p "$FONT_DIR"
docker run --rm --user root -v "$PWD/$FONT_DIR:/font" -e "OWNER=$(id -u):$(id -g)" "$IMAGE" sh -c '
  apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends fonts-tlwg-loma-ttf >/dev/null &&
  cp /usr/share/fonts/truetype/tlwg/Loma.ttf /font/thai-font.ttf &&
  cp /usr/share/doc/fonts-tlwg-loma-ttf/copyright /font/thai-font.copyright &&
  chown -R "$OWNER" /font' >/dev/null 9>&- \
  || { echo "FAIL setup: couldn't take the Thai font from Debian's fonts-tlwg-loma-ttf (is the network up?)" >&2; exit 1; }
echo "Thai font: $(wc -c < "$FONT_DIR/thai-font.ttf") bytes from Debian's fonts-tlwg-loma-ttf"

mkdir -p "$KEPT"
docker run --rm --name "$CONTAINER" --user "$(id -u):$(id -g)" \
  --add-host auth.localhost:host-gateway --add-host issuer.localhost:host-gateway \
  --add-host vdr.localhost:host-gateway --add-host adapter.localhost:host-gateway \
  --add-host mimoto.localhost:host-gateway \
  -v "$PWD/src/tools/print_check.py:/check/print_check.py:ro" \
  -v "$PWD/src/tools/version_folder.py:/check/version_folder.py:ro" \
  -v "$PWD/tests/fixtures/print-check-template.html:/check/template.html:ro" \
  -v "$PWD/$INST/smoke.json:/installation/smoke.json:ro" \
  -v "$PWD/$INST/mock/keycloak-realm.json:/installation/mock/keycloak-realm.json:ro" \
  -v "$PWD/$INST/vcga/issuers.json:/installation/vcga/issuers.json:ro" \
  -v "$PWD/$INST/vdr/templates:/templates" \
  -v "$PWD/$KEPT:/kept" \
  -v "$OUT:/out" \
  "ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest}" \
  python /check/print_check.py --installation /installation --templates /templates --kept /kept \
    --test-template /check/template.html --out /out --thai-note "$THAI_NOTE" ${1:+--student "$1"} 9>&- \
  && status=0 || status=$?
echo "PDFs: $OUT"
exit "$status"
