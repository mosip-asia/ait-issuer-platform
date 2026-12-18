#!/usr/bin/env bash
# The Portal's database role check: connects to inji_certify as certify_reader, with its password, and checks that the
# role reads the ledger columns the Portal shows and nothing else. Prints PASS or FAIL per assertion, then RESULT.
#
#   scripts/reader-role-check.sh        against the stack's database container (docker compose exec), with the
#                                       CERTIFY_DB_PASSWORD Compose gave it from .env
#   scripts/reader-role-check.sh psql   with a psql on PATH; libpq's PGHOST and PGPORT pick the server, and the password
#                                       is CERTIFY_DB_PASSWORD from the environment (CI)
#
# deploy/base/certify_reader.sql creates the role; scripts/deploy.sh runs it on every deploy.
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT_DIR"

if [ $# -eq 0 ]; then
  # To the database's name on Certify's network, as the Portal connects: the image trusts its socket and 127.0.0.1
  # without a password, so only this path checks the password.
  PSQL=(docker compose exec -T -e CHECK_PASSWORD database sh -c 'PGPASSWORD="${CHECK_PASSWORD-$CERTIFY_DB_PASSWORD}" exec psql -h database "$@"'
    psql)
else
  if [ -z "${CERTIFY_DB_PASSWORD:-}" ]; then
    echo "CERTIFY_DB_PASSWORD is not set: set it to certify_reader's password" >&2
    exit 1
  fi
  export PGPASSWORD="$CERTIFY_DB_PASSWORD"
  PSQL=("$@")
fi

as_reader() {
  # CHECK_PASSWORD, when set, is the password to try instead of certify_reader's own.
  PGPASSWORD="${CHECK_PASSWORD-${CERTIFY_DB_PASSWORD:-}}" "${PSQL[@]}" -X -q -t -A -U certify_reader -d inji_certify -v ON_ERROR_STOP=1 -c "$1" 2>&1
}

failed=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; failed=1; }

# expect_refused <assertion> <refusal> <sql>: the statement fails with this refusal, not with any other error.
expect_refused() {
  local out
  if out="$(as_reader "$3")"; then
    fail "$1" "it ran"
  elif grep -qF "$2" <<<"$out"; then
    pass "$1"
  else
    fail "$1" "$out"
  fi
}

out="$(as_reader "SELECT current_user")"
if [ "$out" = "certify_reader" ]; then pass "current_user is certify_reader"; else fail "current_user is certify_reader" "$out"; fi

if out="$(as_reader "SELECT id, credential_id, issuance_date, credential_type, indexed_attributes,
                            credential_status_details FROM certify.ledger LIMIT 1")"; then
  pass "SELECT of the granted ledger columns works"
else
  fail "SELECT of the granted ledger columns works" "$out"
fi

expect_refused "SELECT of certify.credential_config is refused" "permission denied for table credential_config" \
  "SELECT 1 FROM certify.credential_config LIMIT 1"
# The id is given, so the refusal is the table's and not its sequence's. Rolled back: a role that can write leaves no row.
expect_refused "INSERT into certify.ledger is refused" "permission denied for table ledger" \
  "BEGIN; INSERT INTO certify.ledger (id, issuer_id, issuance_date, credential_type)
   VALUES (-1, 'role-check', now(), 'role-check'); ROLLBACK"
expect_refused "CREATE TEMP TABLE is refused" "permission denied to create temporary tables" \
  "CREATE TEMP TABLE reader_role_check (x int)"

# Only a connection that checks the password can refuse a wrong one: see the note by PSQL above.
if out="$(CHECK_PASSWORD="${CERTIFY_DB_PASSWORD:-}-wrong" as_reader "SELECT 1")"; then
  fail "a wrong password is refused" "it connected"
elif grep -qF "password authentication failed" <<<"$out"; then
  pass "a wrong password is refused"
else
  fail "a wrong password is refused" "$out"
fi

if [ "$failed" -eq 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL"; fi
exit "$failed"
