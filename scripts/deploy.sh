#!/usr/bin/env bash
# ==============================================================================
# Deploy or update the AIT Issuer Platform Compose stack on the host.
# ==============================================================================
# Usage:
#   ./scripts/deploy.sh [installation] [--tag <tag>] [--wipe] [--build] [--sparse]
#
# Examples:
#   ./scripts/deploy.sh
#   ./scripts/deploy.sh ait
#   ./scripts/deploy.sh ait --tag v0.0.6
#   ./scripts/deploy.sh ait --wipe
#   ./scripts/deploy.sh hackathon
# ==============================================================================
set -euo pipefail

# ANSI color codes
BOLD="\033[1m"
GREEN="\033[0;32m"
RED="\033[0;31m"
BLUE="\033[0;34m"
YELLOW="\033[1;33m"
NC="\033[0m"

log_info() { echo -e "${BLUE}${BOLD}[DEPLOY]${NC} $*"; }
log_ok() { echo -e "${GREEN}${BOLD}[OK]${NC} $*"; }
log_warn() { echo -e "${YELLOW}${BOLD}[WARN]${NC} $*"; }
log_err() { echo -e "${RED}${BOLD}[ERROR]${NC} $*" >&2; }

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT_DIR"

update_env_var() {
  local file="$1"
  local key="$2"
  local val="$3"

  if grep -E "^[[:space:]]*${key}=" "$file" >/dev/null 2>&1; then
    local tmp
    tmp="$(mktemp)"
    sed -E "s|^[[:space:]]*${key}=.*|${key}=${val}|" "$file" > "$tmp"
    cat "$tmp" > "$file"
    rm -f "$tmp"
  else
    echo "${key}=${val}" >> "$file"
  fi
}

INSTALLATION="${INSTALLATION:-${TENANT:-ait}}"
TENANT="${TENANT:-$INSTALLATION}"
WIPE_FLAG=false
BUILD_FLAG=false
INIT_ENV_FLAG=false
SPARSE_FLAG=false
DEPLOY_TAG="${IMAGE_TAG:-}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --wipe|wipe)
      WIPE_FLAG=true
      shift
      ;;
    --build|build)
      BUILD_FLAG=true
      shift
      ;;
    --init-env|init-env)
      INIT_ENV_FLAG=true
      shift
      ;;
    --sparse|sparse)
      SPARSE_FLAG=true
      shift
      ;;
    --tag)
      DEPLOY_TAG="$2"
      shift 2
      ;;
    --tenant)
      INSTALLATION="$2"
      TENANT="$2"
      shift 2
      ;;
    --installation)
      INSTALLATION="$2"
      TENANT="$2"
      shift 2
      ;;
    -*)
      log_err "Unknown option: $1"
      exit 1
      ;;
    *)
      INSTALLATION="$1"
      TENANT="$1"
      shift
      ;;
  esac
done

log_info "Starting deployment of ait-issuer-platform (tenant: ${INSTALLATION})..."
export INSTALLATION
export TENANT

# 0. Sparse checkout (keep server minimal: only deploy/${INSTALLATION}, deploy/base, scripts, docker)
IS_SPARSE="$(git config --get core.sparseCheckout 2>/dev/null || true)"
if [ "$SPARSE_FLAG" = true ] || [ "${SPARSE_CHECKOUT:-false}" = "true" ] || [ "$IS_SPARSE" = "true" ]; then
  if [ -d .git ] && command -v git >/dev/null 2>&1; then
    log_info "Synchronizing git sparse-checkout (deploy/${INSTALLATION}, deploy/base, scripts, docker)..."
    bash scripts/sync-sparse.sh "$INSTALLATION"
  fi
fi

# 1. Verify .env is set and up-to-date against .env.example
if [ "$INIT_ENV_FLAG" = true ] && [ ! -f .env ]; then
  if [ -f .env.example ]; then
    log_warn "Creating .env from .env.example (--init-env requested)..."
    cp .env.example .env
  fi
fi

if [ ! -f .env ]; then
  log_err "No .env file found! Deployment requires an environment configuration."
  log_info "Please create .env from .env.example and configure environment settings:"
  echo "    cp .env.example .env"
  exit 1
fi

# 1b. Certify's keystore. The key generated here never signs: Certify adds its own keys to this file and signs with one
# it creates in its database. So the issuer's ID, CERTIFY_DID, comes from the running Certify (step 6b), not from here.
KEYSTORE_DIR="deploy/${INSTALLATION}/private_key/CERTIFY_PKCS12"
KEYSTORE_FILE="${KEYSTORE_DIR}/local.p12"

if [ ! -f "$KEYSTORE_FILE" ]; then
  log_info "No keystore found at ${KEYSTORE_FILE}. Generating one for ${INSTALLATION}..."
  mkdir -p "$KEYSTORE_DIR"
  if [ -x ".venv/bin/tools" ]; then
    .venv/bin/tools did --generate "$KEYSTORE_FILE" >/dev/null 2>&1 || true
  elif command -v uv >/dev/null 2>&1; then
    uv run tools did --generate "$KEYSTORE_FILE" >/dev/null 2>&1 || true
  elif command -v python3 >/dev/null 2>&1 && [ -f "src/tools/did.py" ]; then
    python3 src/tools/did.py --generate "$KEYSTORE_FILE" >/dev/null 2>&1 || true
  elif command -v docker >/dev/null 2>&1; then
    docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd):/work" -w /work "ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest}" tools did --generate "$KEYSTORE_FILE" >/dev/null 2>&1 || true
  fi
fi

log_info "Checking environment configuration against .env.example..."
if ! bash scripts/check-env.sh; then
  log_err ".env configuration check failed. Update .env before deploying."
  exit 1
fi
log_ok "Environment configuration is verified and up-to-date."

# 2. Synchronize deployment tag and tenant with .env
if [ -z "$DEPLOY_TAG" ]; then
  if [ -d .git ] && command -v git >/dev/null 2>&1; then
    DEPLOY_TAG="$(git describe --tags --exact-match 2>/dev/null || true)"
  fi
fi

if [ -n "$DEPLOY_TAG" ]; then
  log_info "Updating IMAGE_TAG in .env to match deployment tag '${DEPLOY_TAG}'..."
  update_env_var ".env" "IMAGE_TAG" "$DEPLOY_TAG"
  export IMAGE_TAG="$DEPLOY_TAG"
else
  CURRENT_TAG="$(grep -E '^IMAGE_TAG=' .env 2>/dev/null | cut -d '=' -f2 | tr -d ' "\r' || echo "latest")"
  export IMAGE_TAG="${CURRENT_TAG:-latest}"
  log_info "Using existing IMAGE_TAG '${IMAGE_TAG}' from .env."
fi

# Synchronize INSTALLATION and optional TENANT with .env
update_env_var ".env" "INSTALLATION" "$INSTALLATION"
if grep -E "^[[:space:]]*TENANT=" .env >/dev/null 2>&1; then
  update_env_var ".env" "TENANT" "$INSTALLATION"
fi

# Determine Certify Base URL (prefer CERTIFY_PUBLIC_BASE_URL, default to http://issuer.localhost)
CERTIFY_URL="$(grep -E '^CERTIFY_PUBLIC_BASE_URL=' .env 2>/dev/null | cut -d '=' -f2 | tr -d ' "\r' || echo "")"
CERTIFY_URL="${CERTIFY_URL:-http://issuer.localhost}"

# 3. Pull pre-built images or build locally
if [ "$BUILD_FLAG" = true ]; then
  log_info "Building images locally (--build specified)..."
  bash scripts/build.sh
else
  log_info "Pulling pre-built images from container registry..."
  docker compose pull --quiet --ignore-pull-failures || log_warn "Pull completed with warnings (continuing with cached images if present)..."
  local_ts_img="ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest}"
  if ! docker image inspect "$local_ts_img" >/dev/null 2>&1; then
    log_info "Building local helper services (template-sync)..."
    docker compose build template-sync --quiet || true
  fi
fi

# 4. Tear down existing stack
log_info "Tearing down existing stack..."
if [ "$WIPE_FLAG" = true ]; then
  log_warn "Wiping database and volumes (--wipe specified)..."
  docker compose down -v --remove-orphans
else
  docker compose down --remove-orphans
fi

# 5. Start fresh stack
log_info "Starting compose services..."
docker compose up -d --remove-orphans

# 5b. The Portal's read-only database role, on every run: deploy/base/certify_reader.sql creates certify_reader when
# missing and sets its password (CERTIFY_DB_PASSWORD, which Compose passes to the database container) and its grants,
# on a fresh or an existing database. scripts/reader-role-check.sh checks it.
log_info "Waiting for the database to be healthy..."
if ! docker compose up -d --wait database; then
  log_err "The database did not become healthy. Recent logs:"
  docker compose logs --tail 50 database
  exit 1
fi
log_info "Creating or updating the Portal's read-only database role (certify_reader)..."
if ! docker compose exec -T database sh -c 'psql -X -q -U "$POSTGRES_USER" -d inji_certify -f -' \
    < deploy/base/certify_reader.sql; then
  log_err "Setting up certify_reader failed (deploy/base/certify_reader.sql)."
  exit 1
fi
log_ok "certify_reader is up to date."

# 6. Wait for Inji Certify to initialize
log_info "Waiting for Inji Certify issuer engine to initialize at ${CERTIFY_URL}..."
TIMEOUT="${DEPLOY_TIMEOUT:-180}"

check_ready() {
  local code
  # 1. Direct probe against configured CERTIFY_URL (following redirects with -L, require HTTP 200)
  code="$(curl -skL -o /dev/null -w "%{http_code}" --max-time 5 "${CERTIFY_URL}/.well-known/openid-credential-issuer" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then
    return 0
  fi
  code="$(curl -skL -o /dev/null -w "%{http_code}" --max-time 5 "${CERTIFY_URL}/v1/certify/.well-known/openid-credential-issuer" 2>/dev/null || true)"
  if [ "$code" = "200" ]; then
    return 0
  fi

  # 2. Loopback probe for cloud VMs (in case public hairpin routing is restricted on GCE)
  local domain
  domain="$(echo "$CERTIFY_URL" | sed -E 's|^https?://([^:/]+).*|\1|')"
  if [[ "$CERTIFY_URL" == https://* ]]; then
    local secure_port="${TRAEFIK_WEBSECURE_PORT:-443}"
    code="$(curl -skL -o /dev/null -w "%{http_code}" --max-time 5 \
      --resolve "${domain}:${secure_port}:127.0.0.1" \
      "${CERTIFY_URL}/.well-known/openid-credential-issuer" 2>/dev/null || true)"
    if [ "$code" = "200" ]; then
      return 0
    fi
  elif [[ "$CERTIFY_URL" == *"localhost"* ]]; then
    local web_port="${TRAEFIK_WEB_PORT:-80}"
    code="$(curl -skL -o /dev/null -w "%{http_code}" --max-time 5 \
      -H "Host: issuer.localhost" \
      "http://127.0.0.1:${web_port}/.well-known/openid-credential-issuer" 2>/dev/null || true)"
    if [ "$code" = "200" ]; then
      return 0
    fi
  fi

  return 1
}

wait_for_certify() {
  local elapsed=0
  until check_ready; do
    if [ "$elapsed" -ge "$TIMEOUT" ]; then
      log_err "Inji Certify failed to become ready within ${TIMEOUT}s. Recent logs:"
      docker compose logs --tail 50 certify
      exit 1
    fi
    sleep 5
    elapsed=$((elapsed + 5))
    if [ $((elapsed % 15)) -eq 0 ]; then
      log_info "Still waiting for Certify to become ready (${elapsed}/${TIMEOUT}s)..."
    fi
  done
  log_ok "Inji Certify is ready (elapsed: ${elapsed}s)!"
}
wait_for_certify

# 6b. The issuer's ID. CERTIFY_DID must be the ID of the key Certify signs with, or verifiers reject what it issues.
# Certify creates that key in its database at its first start (or after --wipe) and lists it in did.json a little after
# it first answers. When .env holds another ID, template-sync and Certify start again with the right one.
signing_key_id() {
  curl -skfL --max-time 10 "${CERTIFY_URL}/.well-known/did.json" 2>/dev/null \
    | jq -r '.verificationMethod[0].publicKeyMultibase // empty | "did:key:" + .' 2>/dev/null || true
}

wait_for_signing_key() {  # sets LIVE_DID
  local elapsed=0
  until LIVE_DID="$(signing_key_id)" && [ -n "$LIVE_DID" ]; do
    if [ "$elapsed" -ge "$TIMEOUT" ]; then
      log_err "Certify listed no signing key in did.json within ${TIMEOUT}s. Recent logs:"
      docker compose logs --tail 50 certify
      exit 1
    fi
    sleep 5
    elapsed=$((elapsed + 5))
  done
}

log_info "Reading the ID of the key Certify signs with..."
wait_for_signing_key
ENV_DID="$(grep -E '^[[:space:]]*CERTIFY_DID=' .env | cut -d '=' -f2 | tr -d ' "\r' || true)"
if [ "$ENV_DID" = "$LIVE_DID" ]; then
  log_ok "CERTIFY_DID is the signing key's ID."
else
  log_warn "CERTIFY_DID in .env is ${ENV_DID}, but Certify signs with ${LIVE_DID}."
  log_info "Writing the signing key's ID to .env and starting template-sync and Certify again..."
  update_env_var ".env" "CERTIFY_DID" "$LIVE_DID"
  docker compose up -d
  wait_for_certify
  wait_for_signing_key
fi

# 7. Run post-deployment smoke test
log_info "Running post-deployment smoke test..."
SMOKE_CMD="bash scripts/smoke-test-certify.sh ${CERTIFY_URL}"
if ! eval "$SMOKE_CMD"; then
  log_err "Post-deployment smoke test failed. Recent logs:"
  docker compose logs --tail 50 certify
  exit 1
fi
log_ok "Post-deployment smoke test passed."

# 8. Stack status summary
echo ""
echo -e "${GREEN}${BOLD}Stack status:${NC}"
docker compose ps
echo ""
echo -e "${GREEN}${BOLD}✅ Deployment of ait-issuer-platform completed successfully!${NC}"
