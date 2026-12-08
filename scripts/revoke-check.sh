#!/usr/bin/env bash
# ==============================================================================
# Search, revoke and restore a transcript's hard copy through the Admin Portal, and check what the Verifier reports.
# Local only; made-up students only.
# ==============================================================================
# Run from the repository root after scripts/mimoto-up.sh, with the Portal up:
#   docker compose --profile portal-gateway up -d demo-app
# It runs src/tools/revoke_check.py in the ait-vc image, which reaches Keycloak, Certify, the mock Adapter, Mimoto, the
# Portal and the Verifier through Traefik by their *.localhost names. It prints one transcript through Mimoto, reads
# the credential from the hard copy's QR code, finds it in the Portal by tokenSub, revokes it there and waits for the
# Verifier to report it revoked (at most 70 seconds), then restores it and waits for the Verifier to report it valid
# (at most 90 seconds). The run leaves the credential it issued valid and in Certify's ledger; the hard copy is kept in
# a temporary folder the output names. Each line says PASS or FAIL; the run ends with "revoke check: PASS" and status 0, or status 1.
#
# The ait-vc image has no QR reader: the check installs zxing-cpp (ZXING_CPP below) from PyPI into the container for
# the run, so it needs the internet.
#
# Usage:
#   ./scripts/revoke-check.sh [student]     a made-up student of the stand-in realm; default: smoke.json's eligible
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
ZXING_CPP=zxing-cpp==2.3.0

OUT=$(mktemp -d)
chmod a+rwx "$OUT"
docker run --rm \
  --add-host auth.localhost:host-gateway --add-host issuer.localhost:host-gateway \
  --add-host adapter.localhost:host-gateway --add-host mimoto.localhost:host-gateway \
  --add-host portal.localhost:host-gateway --add-host verifier.localhost:host-gateway \
  -e UV_CACHE_DIR=/tmp/uv-cache -e ZXING_CPP="$ZXING_CPP" \
  -v "$PWD/src/tools/print_check.py:/check/print_check.py:ro" \
  -v "$PWD/src/tools/version_folder.py:/check/version_folder.py:ro" \
  -v "$PWD/src/tools/revoke_check.py:/check/revoke_check.py:ro" \
  -v "$PWD/$INST/smoke.json:/installation/smoke.json:ro" \
  -v "$PWD/$INST/mock/keycloak-realm.json:/installation/mock/keycloak-realm.json:ro" \
  -v "$PWD/$INST/vcga/issuers.json:/installation/vcga/issuers.json:ro" \
  -v "$OUT:/out" \
  "ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest}" \
  sh -c 'uv pip install --quiet --target /tmp/qr "$ZXING_CPP" >/tmp/qr.log 2>&1 \
           || { cat /tmp/qr.log; echo "FAIL setup: couldnt install $ZXING_CPP from PyPI (is the network up?)"; exit 1; }
         PYTHONPATH="/tmp/qr:$PYTHONPATH" exec python /check/revoke_check.py --installation /installation --out /out "$@"' \
  revoke-check ${1:+--student "$1"} \
  && status=0 || status=$?
echo "Hard copy: $OUT"
exit "$status"
