---
title: "Stage 1: Inji Certify Day-0 Deployment Guide"
description: "Step-by-step operational runbook for deploying Inji Certify (the Issuer engine), configuring tenant templates and SQL seeds, deriving the did:key from the keystore, discovering the Keycloak JWKS endpoint, connecting to the upstream SIS Adapter, verifying OpenID4VCI discovery, and keeping Certify's logs on a volume (how to read them, what they can and can't say, a PASS/FAIL check, and running it on dev)."
tags:
  - guide
  - deployment
  - certify
  - issuer
  - sis-adapter
  - openid4vci
  - did-key
  - jwks
---

# Stage 1: Inji Certify Day-0 Deployment Guide

This guide covers the **initial (Day-0) deployment of Inji Certify**, the core credential issuer engine of the platform.

```mermaid
flowchart LR
    subgraph CertifyStack["Inji Certify Stack (Docker Compose)"]
        Certify["Inji Certify Engine<br>(ghcr.io/mosip-asia/ait-certify)"]
        Plugin["IssuerDataProviderPlugin<br>(Pre-baked in container JAR)"]
        DB[(PostgreSQL<br>inji_certify)]
        Sync["Template Sync<br>(certify-template-sync:local)"]
        VDR["VDR Registry<br>(vdr.dpi.ait.ac.th)"]
        Keystore["PKCS12 Keystore<br>(local.p12 / HSM)"]
        Certify --- Plugin
        Certify --- DB
        Certify --- Keystore
        Sync --> DB
    end

    subgraph Upstream["Upstream Infrastructure"]
        JWKS["Keycloak JWKS<br>(AUTH_SERVER_JWKS_URL)"]
        Adapter["SIS Data Adapter<br>(GET /student/{sub}/student-id)"]
    end

    Certify -->|"1. Read-only JWKS Fetch"| JWKS
    Plugin -->|"2. Query Student Record"| Adapter
    Certify -->|"3. Resolve Context Schemas"| VDR
    Certify -.->|"4. Expose Public DID Doc"| DID[".well-known/did.json<br>(did:key:z6Mkp...)"]
```

> [!IMPORTANT]
> **Decoupled Architecture:**
> Inji Certify is an **OAuth 2.0 Resource Server**, NOT an OAuth client.
> - Certify does **not** register as a client in Keycloak.
> - Keycloak has **zero** knowledge of Certify.
> - Certify only reads Keycloak's public keys (`AUTH_SERVER_JWKS_URL`) to verify token signatures when a wallet presents an access token.
> 
> **Day-0 Deployment Scope (Student ID First):**
> In Day-0, Certify is configured to issue the **AIT Student ID Card** (`StudentIdCredential`, `AitIdCredential`) via scope `ait_student_id_vc_ldp` reading from `GET /student/{sub}/student-id`. Academic Transcript issuance via `GET /student/{sub}/transcript` is deferred to Phase 2.

---

## 1. Tenant Configuration Structure (`deploy/<tenant>/certify/`)

All Certify-dependent configuration for a tenant (Velocity templates, database seed SQL, properties, and verification config) is isolated under `deploy/<tenant>/certify/`:

```
deploy/ait/certify/
├── certify-installation.properties    # Certify Spring properties (adapter URL, gate toggle, timeouts)
├── certify_seed.sql                  # PostgreSQL seed inserting credential_config rows
├── vp_request_config.json            # Presentation request configuration
└── credentials/                      # Inji Certify credential definitions & Velocity templates
    ├── ait-transcript.json           # AIT Transcript: claims, scope, and Velocity signing template
    └── ait-student-id.json           # AIT Student ID Card credential definition
```

### Key Tenant Files:
1. **`credentials/*.json` (Velocity Templates)**:
   Contains the W3C credential schema, scope, and the `vc_template` Velocity template string that Certify populates when signing credentials.
2. **`certify-installation.properties`**:
   Configures Certify's `IssuerDataProviderPlugin`, specifying the `CERTIFY_RECORD_URL`, timeouts, allowed audiences, and `did-url`.
3. **`certify_seed.sql`**:
   Contains the SQL statements used to initialize or refresh the database. (Also synchronized automatically on boot by `template-sync`).

---

## 2. Upstream Data Source Integration (`sis-adapter`)

Inji Certify's `IssuerDataProviderPlugin` queries your university's Student Information System (SIS) API.

### API Contract (`docs/contracts/adapter-openapi.yaml`)

For Day-0 Student ID issuance, the SIS Adapter serves:
```http
GET /student/{sub}/student-id
```
- **Path Parameter**: `{sub}` is the student's registration ID (e.g. `st120001`).
- **Response**: HTTP 200 with JSON payload (`StudentIdRecord`):
  ```json
  {
    "studentId": "st120001",
    "fullName": "Nara Wattanakul",
    "affiliation": "Student",
    "faculty": "School of Engineering and Technology",
    "academicProgram": "M.Eng Computer Science",
    "studentStatus": "Active",
    "issueDate": "2026-09-17",
    "expiryDate": "2027-09-17"
  }
  ```
- **Status Codes**:
  - `200 OK`: Valid student record.
  - `404 Not Found`: Student does not exist or user is not a student (Certify fails closed with `no_record`).
  - `500 Internal Error`: Adapter error (Certify returns `adapter_error`).

*(Note: For Phase 2 Academic Transcript issuance, the Adapter also serves `GET /student/{sub}/transcript` with full course grades, GPA, credits, and degree conferral details).*

---

## 3. Cryptographic Identity & Keystore Configuration (`did:key`)

### A. What is `did:key`?
`did:key` is a W3C Decentralized Identifier method where the cryptographic public key is encoded directly inside the identifier string itself:
- Format: `did:key:z6Mkp...` (for Ed25519 signing keys).
- The `z` prefix indicates Multibase Base58btc encoding, and the bytes encode the Ed25519 public key multicodec (`0xed01` prefix followed by the 32-byte public key).
- **Why this matters**: Any verifier worldwide can verify credentials issued by `did:key` completely offline without querying a blockchain or external server.

### B. Keystore Configuration & Lifecycle Management

Certify loads its Ed25519 private key from the keystore mounted into `/home/inji/CERTIFY_PKCS12/local.p12`:
- Keystore file: `deploy/<tenant>/private_key/CERTIFY_PKCS12/local.p12`
- Configurable environment variables:
  ```ini
  KEYSTORE_TYPE=PKCS12
  KEYSTORE_PASS=local
  ```
  *(For production environments using a Hardware Security Module, `KEYSTORE_TYPE=PKCS11` is used).*

#### How the Keystore is Created & Managed:
You can provision and manage `local.p12` using one of the following methods:

1. **Option 1: Automatic Keystore Provisioning & DID Synchronization via `deploy.sh` (Recommended / Zero-Manual Setup)**
   The deployment runner `./scripts/deploy.sh <tenant>` handles the entire keystore and DID lifecycle automatically:
   - On initial Day-0 deployment, if `deploy/<tenant>/private_key/CERTIFY_PKCS12/local.p12` does not exist, `deploy.sh` automatically creates the parent directory and generates a fresh Ed25519 keypair inside `local.p12` (ensuring `0644` file permissions so container user `inji` UID 1001 can read it).
   - It extracts the live public multibase key (`did:key:z6Mk...`) using `tools did --p12`.
   - It automatically synchronizes `CERTIFY_DID` inside `.env` before launching the Docker Compose stack.
   - **Direct Database Seeding (`template-sync`)**: The `template-sync` service mounts `local.p12` directly (`/app/keys/CERTIFY_PKCS12/local.p12:ro`) and reads the public key directly from the keystore, automatically seeding `credential_config.did_url` in PostgreSQL without manual copy-pasting.

2. **Option 2: Pre-generate or Inspect Keystore Manually via `tools did` (Offline / Standalone CLI)**
   If you want to generate or inspect the keystore ahead of time before running deployment:

   - **Generate a new keystore via Docker** (no host Python or dependencies required):
     ```bash
     docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd):/work" -w /work \
       ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest} \
       tools did --generate deploy/ait/private_key/CERTIFY_PKCS12/local.p12
     ```

   - **Generate a new keystore via `uv` (Local Development)**:
     ```bash
     uv run tools did --generate deploy/ait/private_key/CERTIFY_PKCS12/local.p12
     ```

   - **Inspect and extract `did:key` from an existing `.p12` keystore**:
     ```bash
     # Via Docker
     docker run --rm -v "$(pwd):/work" -w /work \
       ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest} \
       tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12

     # Or via uv
     uv run tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12
     ```

   > [!TIP]
   > **Permission Denied Troubleshooting**: If Inji Certify previously ran on this host, Docker may have created `deploy/<tenant>/private_key/CERTIFY_PKCS12` owned by `root` or `inji` (UID 1001). If generating a keystore fails with permission denied, remove the old directory first:
   > ```bash
   > sudo rm -rf deploy/ait/private_key/CERTIFY_PKCS12
   > ```

3. **Option 3: Manual Generation via OpenSSL CLI (Low-Level Fallback)**
   If creating the keystore manually using standard Linux utilities without Python:
   ```bash
   mkdir -p deploy/ait/private_key/CERTIFY_PKCS12
   openssl genpkey -algorithm ED25519 -out /tmp/ed25519-key.pem
   openssl req -new -x509 -key /tmp/ed25519-key.pem -out /tmp/ed25519-cert.pem -days 3650 \
     -subj "/C=TH/ST=Bangkok/O=AIT/CN=CERTIFY_VC_SIGN_ED25519"
   openssl pkcs12 -export -in /tmp/ed25519-cert.pem -inkey /tmp/ed25519-key.pem \
     -out deploy/ait/private_key/CERTIFY_PKCS12/local.p12 -name CERTIFY_VC_SIGN_ED25519 -passout pass:local
   chmod 644 deploy/ait/private_key/CERTIFY_PKCS12/local.p12
   rm -f /tmp/ed25519-key.pem /tmp/ed25519-cert.pem
   ```

---

### C. ⚠️ Critical Invariant: Strict Immutability of `CERTIFY_DID` and Keystore

> [!CAUTION]
> ### ONCE ISSUANCE COMMENCES, `CERTIFY_DID` AND `local.p12` CAN NEVER BE CHANGED!
>
> In W3C Verifiable Credentials using the `did:key` method:
> 1. **Cryptographic Signature Binding**: Every signed credential embeds the issuer's identifier and proof:
>    ```json
>    {
>      "issuer": "did:key:z6MkhsC1EojKdBoLzPY2kL2mFLSMJbQVC83M2CsnYGwghcsE",
>      "proof": {
>        "type": "Ed25519Signature2020",
>        "verificationMethod": "did:key:z6MkhsC1EojKdBoLzPY2kL2mFLSMJbQVC83M2CsnYGwghcsE#key-1"
>      }
>    }
>    ```
> 2. **Global Verification Failure**: Per W3C specifications, verifiers (such as Inji Verify, third-party employer verification systems, and other universities) verify the digital signature using **only** the public key encoded inside the `did:key` string.
> 3. **Catastrophic Impact of Key / DID Changes**:
>    - If `CERTIFY_DID` or `local.p12` is modified, regenerated, or replaced, **EVERY CREDENTIAL PREVIOUSLY ISSUED TO STUDENTS OR HOLDERS BECOMES PERMANENTLY UNVERIFIABLE AND INVALID**.
>    - Any student presenting an existing Student ID or Academic Transcript to a verifier will fail with a cryptographic signature mismatch error (`FAILED_SIGNATURE`).
> 4. **Revocation Authority Lost**: W3C Bitstring Status Lists and StatusList2021 are signed and controlled by the original issuer DID. A new DID has no authority to update or revoke credentials issued under a previous DID.
> 5. **Backup & Disaster Recovery Requirement**:
>    - Treat `deploy/<tenant>/private_key/CERTIFY_PKCS12/local.p12` and `CERTIFY_DID` in `.env` as **permanent institutional root secrets**.
>    - Back up the keystore file to secure, encrypted disaster-recovery storage.
>    - Never delete or wipe the keystore volume after initial issuance begins.

---

### D. How `CERTIFY_DID` and Keystore Key Derivation Work

> [!IMPORTANT]
> **Understanding Certify's DID Document Architecture:**
> In Inji Certify:
> 1. **Cryptographic Public Key (Derived from Keystore)**: On startup, Certify loads the Ed25519 signing certificate from the keystore (`local.p12` under alias `CERTIFY_VC_SIGN_ED25519`), extracts the raw 32-byte public key, prepends the multicodec `0xed01`, and encodes it in Base58btc with prefix `z`. This is exposed dynamically inside the DID document at `.verificationMethod[0].publicKeyMultibase` (e.g. `z6MknvXD49undgXJCPeXFhVr4abNqu1S7jWqeSvis2PFr6EH`).
> 2. **DID Document Root Identifier (`.id`) & Controller**: Certify does **not** dynamically synthesize `.id` from the keystore key. Instead, it reads the configured `did_url` from the database table `certify.credential_config` (which `template-sync` populates) and from its environment properties (`mosip.certify.data-provider-plugin.did-url=${CERTIFY_DID}`).
> 
> **Eliminating the Chicken-and-Egg Bootstrap Trap:**
> Historically, if `CERTIFY_DID` was unconfigured, running `curl .../.well-known/did.json | jq -r .id` returned a placeholder, requiring manual query of `.verificationMethod[0]`, editing `.env`, and restarting containers.
> 
> In this platform, the chicken-and-egg problem is fully automated:
> 1. **Pre-flight Synchronization (`deploy.sh`)**: When you run `./scripts/deploy.sh <tenant>`, it checks `deploy/<tenant>/private_key/CERTIFY_PKCS12/local.p12`. If missing, it generates it; then it extracts the `did:key` using `tools did --p12` and writes it to `CERTIFY_DID` in `.env` *before* starting Docker Compose.
> 2. **Direct Keystore Reading (`template-sync`)**: `template-sync` mounts `local.p12` directly into `/app/keys/CERTIFY_PKCS12/local.p12:ro`. It inspects `local.p12` on startup to extract the genuine `did:key` and seeds PostgreSQL directly, eliminating discrepancies between `.env`, the database, and the signing key.
> 3. **Certify Boot**: Certify boots with both `.id` and `.verificationMethod[0]` matching the exact key in `local.p12`.
> 
> **Manual Inspection & Verification:**
> If you ever want to verify or inspect the key:
> ```bash
> # Extract from the live running Certify service:
> curl -sf https://issuer.dpi.ait.ac.th/.well-known/did.json | jq -r '"did:key:" + .verificationMethod[0].publicKeyMultibase'
> 
> # Or inspect the local.p12 keystore directly using Docker:
> docker run --rm -v "$(pwd):/work" -w /work ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest} tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12
> 
> # Or using uv on host:
> uv run tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12
> ```

### E. How `CERTIFY_DID` and the Keystore are Applied
- **`deploy.sh`**: Auto-populates `CERTIFY_DID` in `.env` based on `local.p12`.
- **`template-sync`**: Reads `local.p12` directly to extract the multibase public key and updates every credential definition in PostgreSQL (`credential_config.did_url`).
- **`certify-installation.properties`**: Reads `mosip.certify.data-provider-plugin.did-url=${CERTIFY_DID}` and stamps it as the `issuer.id` inside every signed Verifiable Credential.

---

## 4. Token Verification Endpoint (`AUTH_SERVER_JWKS_URL`)

### A. What is `AUTH_SERVER_JWKS_URL`?
Inji Certify is an **OAuth 2.0 Resource Server**. When a student requests a credential, their wallet presents a JWT Bearer access token issued by campus Keycloak:
- The token is signed using Keycloak's private key and carries a Key ID (`kid`) in its header.
- Certify needs Keycloak's public keys to verify that the token is genuine, has not expired, and has not been tampered with.
- Keycloak publishes its public keys at its **JSON Web Key Set (JWKS)** endpoint.

### B. How to Discover `AUTH_SERVER_JWKS_URL`
You can discover the exact JWKS endpoint using standard OpenID Connect discovery:
```bash
curl -sf https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev/.well-known/openid-configuration | jq -r .jwks_uri
```
*Expected Output:*
```text
https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev/protocol/openid-connect/certs
```

### C. How to Configure in `.env`
Set the discovered URLs in `.env`:
```ini
AUTH_SERVER_ISSUER=https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev
AUTH_SERVER_JWKS_URL=https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev/protocol/openid-connect/certs
```

### D. How Certify Validates Incoming Access Tokens (Wallet-Agnostic Design)
Inji Certify is an **OAuth 2.0 Resource Server (RS)** and is completely **wallet-agnostic**. It does not care which wallet (Inji Web, AI4DPI Mobile Wallet, or any other OpenID4VCI-compliant wallet) sends the request.

In `deploy/<tenant>/certify/certify-installation.properties`, Certify defines its allowed audiences strictly as its protected credential endpoints:
```properties
mosip.certify.authn.allowed-audiences={ 
  'http://certify-nginx:80/v1/certify/issuance/credential', 
  'http://certify-nginx/v1/certify/issuance/credential', 
  '${mosip.certify.domain.url}/v1/certify/issuance/credential' 
}
```

When any wallet calls `POST /v1/certify/issuance/credential` with `Authorization: Bearer <token>`:
1. Certify downloads Keycloak's public keys from `AUTH_SERVER_JWKS_URL` (keys are cached automatically in memory).
2. Certify matches the token's `kid` against Keycloak's public keys and verifies the cryptographic signature (e.g. RS256).
3. Certify validates that `token.iss == AUTH_SERVER_ISSUER`.
4. **Audience Verification**: Certify verifies that `token.aud` matches any of its allowed credential endpoints (`${mosip.certify.domain.url}/v1/certify/issuance/credential`). Certify accepts it from **any** wallet client whose token targets this endpoint.
5. Certify extracts `sub` (the student ID) and calls `IssuerDataProviderPlugin`.
6. Certify inspects `token.claims.get("client_id")` and logs the requesting client ID into `certify.ledger` for audit tracking.

If the signature fails, or if `iss` or `aud` does not match, Certify immediately returns HTTP 401 (`invalid_access_token`).

### E. Holder Key Binding Support (`did:jwk` & `did:key`)
Inji Certify supports both standard holder key binding methods in `cryptographic_binding_methods_supported`:
- **`did:jwk`**: Used by web-based wallets (e.g. Inji Web Wallet) generating browser-held ES256/RS256 keys.
- **`did:key`**: Used by native mobile wallets (e.g. AI4DPI Inji Mobile Wallet) aligned with Thailand ETDA recommendations.

During issuance, Certify extracts the holder's public key from the OpenID4VCI proof JWT header (`kid`) and binds it as the credential subject's identifier (`credentialSubject.id = "${_holderId}"`).

---

## 5. Complete `.env` Reference for Certify Day-0

```ini
# ==============================================================================
# Inji Certify Day-0 Configuration (.env)
# ==============================================================================
COMPOSE_PROJECT_NAME=vc-stack
INSTALLATION=ait
IMAGE_TAG=latest

# Edge Ingress & Domains
CERTIFY_PUBLIC_BASE_URL=https://issuer.dpi.ait.ac.th
VDR_BASE_URL=https://vdr.dpi.ait.ac.th

# Cryptographic Identity & Keystore
# Automatically synchronized from deploy/<tenant>/private_key/CERTIFY_PKCS12/local.p12 by deploy.sh:
CERTIFY_DID=did:key:z6MknvXD49undgXJCPeXFhVr4abNqu1S7jWqeSvis2PFr6EH
KEYSTORE_TYPE=PKCS12
KEYSTORE_PASS=local

# Upstream SIS Data Adapter (NetBird VPN or campus network)
# For Day-0 Student ID deployment, point to the student-id endpoint:
CERTIFY_RECORD_URL=http://ait-itserv-dev-vm.netbird.selfhosted:8000/student/{sub}/student-id

# Approval Gate (Keep disabled for Day-0 to test direct adapter data retrieval first)
MOSIP_CERTIFY_GATEWAY_ENABLED=false
MOSIP_CERTIFY_GATEWAY_URL=NO GATEWAY

# Token Verification (Campus Keycloak - oauth-dev)
AUTH_SERVER_ISSUER=https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev
AUTH_SERVER_JWKS_URL=https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev/protocol/openid-connect/certs
```

---

## 6. Step-by-Step Day-0 Execution Runbook

### Step 1: Pre-flight Network & Config Verification
1. Ensure the deployment host has network reachability to both campus Keycloak JWKS and the SIS Adapter:
   ```bash
   # 1. Verify Keycloak JWKS is reachable and contains active RS256 signing keys
   curl -sf https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev/protocol/openid-connect/certs | jq .
   # Expected: A JSON array with at least one key holding "use": "sig" and "alg": "RS256"

   # 2. Verify SIS Adapter host connectivity over NetBird VPN
   ping -c 2 ait-itserv-dev-vm.netbird.selfhosted

   # 3. Inspect available routes exposed on the SIS Adapter (FastAPI / uvicorn)
   curl -s http://ait-itserv-dev-vm.netbird.selfhosted:8000/openapi.json | jq '.paths | keys'

   # 4. Query student record (use -i to inspect HTTP status and response headers):
   # For Academic Transcript:
   curl -i http://ait-itserv-dev-vm.netbird.selfhosted:8000/student/st123456/transcript
   # For Student ID (when deployed on SIS Adapter):
   curl -i http://ait-itserv-dev-vm.netbird.selfhosted:8000/student/st123456/student-id
   ```

   > [!TIP]
   > **Avoid `curl -sf` during initial troubleshooting**: The flags `-s` (silent) and `-f` (fail silently) suppress all HTTP error outputs. If the endpoint returns a 404 or connection error, `curl -sf` outputs nothing. Always use `curl -i` or `curl -v` to see the actual HTTP status code and response headers.
   > If querying `/student/{sub}/student-id` returns `{"detail": "Not Found"}` from `server: uvicorn`, the SIS Adapter on the VM currently implements `/student/{sub}/transcript` only. Configure `CERTIFY_RECORD_URL=http://ait-itserv-dev-vm.netbird.selfhosted:8000/student/{sub}/transcript` in `.env`.

2. Validate environment configuration integrity:
   ```bash
   # Verify all required .env variables exist and are non-empty
   bash scripts/check-env.sh
   ```

### Step 2: Container Image Resolution (Pre-baked vs Local Plugin Build)
- **Standard / Server Deployment (GHCR)**:
  The `IssuerDataProviderPlugin` SPI is pre-compiled and baked directly into `ghcr.io/mosip-asia/ait-certify:${IMAGE_TAG}` at `/home/inji/additional_jars/issuer-data-provider-plugin.jar`. No Maven toolchain or local JAR compilation is needed on the deployment server.

- **Local Developer Iteration (Optional)**:
  If actively modifying plugin Java source code in `src/issuer/`:
  ```bash
  # Build plugin JAR and container image locally
  ./scripts/build.sh
  # Or compile JAR only via containerized builder
  docker compose -f compose.certify-build.yaml run --rm plugin-builder
  ```

### Step 3: Launch Certify & Trust Services
Deploy using the automated deployment runner:
```bash
# Automated deployment (provisions keystore, synchronizes CERTIFY_DID in .env, pulls images, validates config, and starts containers)
./scripts/deploy.sh ait
```
Or start the containers manually via Docker Compose (if `local.p12` already exists and `CERTIFY_DID` is already synchronized in `.env`):
```bash
docker compose -f compose.certify.yaml -f compose.trust.yaml -f compose.traefik.yaml up -d
```

### Step 4: Verify Keystore `did:key` & Cryptographic Binding
Because `./scripts/deploy.sh` and `template-sync` handle keystore detection, key derivation, `.env` synchronization, and database seeding automatically, manual editing of `.env` is no longer required on Day-0.

Confirm that the live public key matches across Certify, the database, and `.env`:
```bash
# 1. Query Certify's DID document to retrieve the genuine public key derived from the keystore (local.p12):
LIVE_DID=$(curl -sf https://issuer.dpi.ait.ac.th/.well-known/did.json | jq -r '"did:key:" + .verificationMethod[0].publicKeyMultibase')
echo "Live Keystore-derived Issuer DID: $LIVE_DID"

# 2. Check the DID document root ID:
DOC_ID=$(curl -sf https://issuer.dpi.ait.ac.th/.well-known/did.json | jq -r .id)
echo "DID Document Root ID: $DOC_ID"

# 3. Check CERTIFY_DID configured in .env:
grep CERTIFY_DID .env
```
All three values should match identically (`did:key:z6Mk...`).

> [!NOTE]
> - Do not query `.id` alone to determine the signing key; as explained in [Section 3.D](#d-how-certify_did-and-keystore-key-derivation-work), `.id` reflects the configured `CERTIFY_DID` while `.verificationMethod[0].publicKeyMultibase` reflects the actual keystore public key.
> - You can also inspect `local.p12` directly using Docker: `docker run --rm -v "$(pwd):/work" -w /work ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG:-latest} tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12` (or on host via `uv run tools did --p12 deploy/ait/private_key/CERTIFY_PKCS12/local.p12`).
> - If you ever replace or restore `local.p12` from backup, simply re-run `./scripts/deploy.sh ait` to re-synchronize `.env` and restart containers cleanly.

### Step 5: Post-Deployment Engine Sanity Check (Without Integration)
To verify that Inji Certify itself is healthy and operational before connecting wallets or issuing credentials, run the following standalone sanity checks:

1. **Run Automated Baseline Smoke Test**:
   ```bash
   bash scripts/smoke-test-certify.sh
   # Or explicitly specify the target URL:
   bash scripts/smoke-test-certify.sh https://issuer.dpi.ait.ac.th
   ```
   *Validates 4 essential engine checkpoints:*
   - `[1/4] System Health & Database`: Reads `/actuator/health`. This step is soft: it never fails the test. Without a token Certify answers `Full authentication is required` (HTTP 200), not `UP`, and the step only notes that the actuator answers ([section 7.A](#a-where-the-files-are-and-how-long-theyre-kept)).
   - `[2/4] Cryptographic Identity & Public Keys`: Verifies keystore loading, extracts live `did:key`, confirms it matches `CERTIFY_DID` in `.env`, and checks public JWKS.
   - `[3/4] OpenID4VCI Discovery & Registered VCs`: Confirms discovery metadata is served and verifies registered credentials (`ait-student-id`, `ait-transcript`).
   - `[4/4] Status List Revocation Registry`: Confirms W3C Bitstring / StatusList2021 endpoint returns HTTP 200 OK.

2. **Verify Certify Application Container Startup**:
   ```bash
   docker compose logs certify | grep "Started InjiCertifyApplication"
   # Or inspect full startup logs:
   docker compose logs certify
   ```
   > [!NOTE]
   > The Compose service name is **`certify`** (e.g. `docker compose logs certify`, not `service`).

3. **Verify OAuth 2.0 Resource Server Security Guard (Fail-Closed Check)**:
   ```bash
   curl -s -o /dev/null -w "HTTP Response: %{http_code}\n" -X POST \
     https://issuer.dpi.ait.ac.th/v1/certify/issuance/credential \
     -H "Content-Type: application/json" -d '{}'
   ```
   *Expected Output*: `HTTP Response: 401`
   *(Confirms Spring Security is actively intercepting and rejecting unauthenticated calls).*

   > [!TIP]
   > Sending an empty POST without `-H "Content-Type: application/json" -d '{}'` causes Spring Boot to return HTTP 500 (`HttpMessageNotReadableException: Required request body is missing`). Always include the JSON content-type and body.

4. **Inspect OpenID4VCI Issuer Discovery Endpoint**:
   ```bash
   curl -sf https://issuer.dpi.ait.ac.th/.well-known/openid-credential-issuer | jq .
   ```
   *Expected Output*: Returns JSON containing:
   - `"credential_issuer": "https://issuer.dpi.ait.ac.th"`
   - `"authorization_servers": ["https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev"]`
   - `"credentials_supported"` containing `StudentIdCredential` and `AitTranscriptCredential`.

5. **Check VDR Context Schema Resolution**:
   ```bash
   curl -sf https://vdr.dpi.ait.ac.th/contexts/student-id/v1.json | jq .
   curl -sf https://vdr.dpi.ait.ac.th/contexts/transcript/v1.json | jq .
   ```

6. **Run Comprehensive Host Validation Suite**:
   ```bash
   bash scripts/check.sh
   ```

---

## 7. Certify's logs

Certify writes two logs to files on a Docker volume, beside its console log: its application log and Tomcat's access log. They outlive a restart and a redeploy. Together with Certify's two tables they record who was issued which credential and every call made to Certify. The settings are in `deploy/base/certify-default.properties` and `compose.certify.yaml`, the same for every Installation, and the [configuration contract](../project/issuer-v0.1/configuration-contract.md#certifys-logs) lists them. Certify's code isn't changed. Thas proves this on the local stack; Jo sets it up on dev from [Running it on dev](#e-running-it-on-dev). Thas owns this section.

### A. Where the files are and how long they're kept

Both logs are on the volume `${COMPOSE_PROJECT_NAME}_certify-logs_${INSTALLATION}` (`vc-stack_certify-logs_ait` on the local `ait` stack), which Certify mounts at `/var/log/certify`:

| File | What it holds | How long it's kept |
|---|---|---|
| `certify.log` | The application log: the same lines as the console, in Spring Boot's text pattern. It rolls every day, and at 10 MB, into gzipped archives named `certify.log.<date>.<n>.gz` | Archives are deleted after 90 days, and when they pass 1 GB in total, oldest first. The 1 GB doesn't count the active file |
| `access_log.<date>.log` | Tomcat's access log: one line per call to Certify (client, time, method, path, HTTP code, size, and the `X-Forwarded-For` chain), written to disk when the call returns | Files are deleted after 90 days. There is no size cap |

Docker keeps its own copy of the console log (`docker compose logs certify`), at most 5 files of 50 MB, and drops it when the container is removed.

Things to know:

- **Times are UTC**, from the container's clock. The Portal shows times in the Installation's time zone (`+07` for `ait`).
- **`./scripts/deploy.sh --wipe` deletes the logs.** It runs `docker compose down -v`, which removes this volume along with the database's.
- **Certify writes the files as `root`** (`user: root` in `compose.certify.yaml`), because the image's own user can't write to a new volume.
- **Noise shortens the 90 days.** The status-list job logs every minute, every status-list GET logs a line, and every error logs a stack trace of about 15 KB. A burst can push the archives past 1 GB, and then the oldest are deleted before 90 days. The tables keep the record regardless. A day with 100 issues and one restart came to about 8.5 MB uncompressed on the local stack (archives are gzipped), far from the cap. The 100 issues are an assumption, not a measurement.
- **Don't poll `/actuator/health` without a token.** Certify answers `Full authentication is required` (HTTP 200) and logs a stack trace of about 15 KB each time. One poll a second writes about 1.3 GB a day, more than the 1 GB cap, which then deletes the issue lines to make room.
- **The actuator serves only `health`.** With a log file set, Spring Boot would also serve the file at `/actuator/logfile`, and `/actuator/loggers` could switch the issue lines off. Certify already asked for a token on its actuator, so this is defence in depth. Without a token, health answers `Full authentication is required`, not `UP`.
- **The first column of the access log is always certify-nginx**, since every call reaches Certify through it. The last column, `X-Forwarded-For`, names who called: the caller's address, then Traefik's. A caller inside the stack that skips Traefik, such as the Portal, shows its own address alone. The caller is a server for most calls: the Wallet's Mimoto for an issue, the Verifier for a status list, the Portal for a revoke or restore. A student's own address appears only when their browser calls Certify directly. On dev, any proxy in front of Traefik adds its address to the chain.
- **The key manager logs only warnings and errors.** At INFO it logs every read of the signing key, 6 to 8 entries an issue, each holding the whole key-store row, its `privateKey` included (the stored, encrypted form). `logging.level...KeymanagerServiceImpl=WARN` keeps those entries out of the files. None of them records an issue: the issue lines come from other classes and stay at INFO.
- **Retention isn't checked at run time.** Logback reports nothing about its rolling policy, so the 90 days and the 1 GB rest on Spring Boot and Tomcat honouring their settings.
- **The files hold student data**: names, programmes, registration numbers and usernames, and callers' IP addresses in the access log. Anyone who can run Docker on the host can read them. With real students, never print them in full, copy them off the host, or show them on screen.

### B. How to read them

From the repository root, while Certify runs:

```bash
docker compose exec certify ls -l /var/log/certify
docker compose exec certify tail -n 50 /var/log/certify/certify.log
# Who was issued a credential: one line per indexed value, here the username
docker compose exec certify grep -h "under key 'tokenSub'" /var/log/certify/certify.log
# The status-list entry each issue claimed, which leads to the ledger row and the credential ID
docker compose exec certify grep -h "Successfully claimed index" /var/log/certify/certify.log
# Every revoke or restore call
docker compose exec certify sh -c "grep -h 'POST /v1/certify/credentials/status ' /var/log/certify/access_log.*"
# An archive
docker compose exec certify sh -c "zcat /var/log/certify/certify.log.<date>.0.gz | grep 'under key'"
```

While Certify is down, read the volume through a container of Certify's image instead: `docker run --rm -v vc-stack_certify-logs_ait:/logs:ro --entrypoint ls ghcr.io/mosip-asia/ait-certify:<tag> -l /logs`.

An issue writes lines like these to `certify.log` (made-up student; `<time>` is UTC, `<trace>` the request's trace ID):

```
<time>  INFO 1 --- [certify] [http-nio-8090-exec-3] [<trace>] io.mosip.certify.utils.LedgerUtils       : Added processed value 'st120001' to indexed attributes under key 'tokenSub'
<time>  INFO 1 --- [certify] [http-nio-8090-exec-3] [<trace>] i.m.c.s.DatabaseStatusListIndexProvider  : Successfully claimed index 59647 for status list: <list ID>
```

A revoke or restore writes one line to `access_log.<date>.log`:

```
<certify-nginx> - - [09/Dec/2026:07:58:04 +0000] "POST /v1/certify/credentials/status HTTP/1.1" 200 424 "<Portal>"
```

### C. What each record can and can't say

- **The issue lines record an issue attempted.** Certify writes them, and the ledger row, before it signs the credential, so a failed signing still leaves them. A credential the Wallet received is one whose ledger row exists and whose request didn't end in an error.
- **The issue lines name the student and the status-list entry, not the credential ID.** The status list and index lead to the ledger row, which holds it.
- **The access log shows when a status call was made, not which credential or whether Certify accepted it.**
- **Nothing names the staff member who revoked.**
- **The full record is Certify's two tables**, read by credential ID.

Which record answers which question, and what each can't say, is in [VC revocation, "The record"](../concepts/vc-revocation.md#the-record).

### D. The check

`scripts/certify-logs-check.sh` prints `PASS` or `FAIL` per step, from what Certify actually wrote to the volume. It counts only lines stamped after the second it starts in, by Certify's own clock, so lines from earlier runs can't make it pass. It needs Docker, `curl` and `python3` on the host, and `INSTALLATION`, `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE` and `CERTIFY_PUBLIC_BASE_URL` in `.env` (`IMAGE_TAG` too for part B).

- **Part A**, on any stack, dev included. It issues nothing. It fetches a status list by an ID made up for the run, and checks that a new application-log line and a new access-log line land on the volume. It then recreates Certify (`docker compose up -d --no-deps --force-recreate certify`, a minute without Certify), fetches again, and checks that the new lines land in the same files and the earlier lines are still there. Last, it checks that `/actuator/logfile` and `/actuator/loggers` answer 404 and that `/actuator/health` is served.
- **Part B**, with `--issue`, on the local `ait` stack only, because dev runs no Mimoto. It issues one transcript to the made-up student `st120001` through the Wallet's Mimoto, then revokes and restores it with the Portal's own calls to Certify. It checks for one new `tokenSub` line with that student, one new claimed-index line naming the new ledger row's list and index, and exactly two new `POST /v1/certify/credentials/status` access lines.

To run both from a fresh clone you need what [Print from the Wallet](./print-from-the-wallet.md#what-you-need) needs: a Linux shell (on Windows, WSL, from a clone in WSL's own home folder), Docker with Compose v2, ports 80 and 8088 free, `*.localhost` resolving to this machine, and the internet.

```bash
git clone https://github.com/mosip-asia/ait-issuer-platform.git ait-transcript
cd ait-transcript
git switch feat/certify-logging
cp .env.example .env
```

Until this work is merged into `dev`, it is on `feat/certify-logging`. Once it is merged, make the third line `git switch dev`. In `.env`, change these three lines and leave the rest as the example has them, so the stack runs the stand-in Keycloak and the mock Adapter and Certify trusts that Keycloak:

```
COMPOSE_FILE=compose.yaml:compose.mock.yaml
AUTH_SERVER_ISSUER=http://auth.localhost/realms/ait
AUTH_SERVER_JWKS_URL=http://auth.localhost/realms/ait/protocol/openid-connect/certs
```

Then start the stack and Mimoto, and run the check:

```bash
./scripts/deploy.sh ait --build
./scripts/mimoto-up.sh
./scripts/certify-logs-check.sh --issue
```

`deploy.sh` ends with Certify's smoke test. `mimoto-up.sh` is safe to run again after a failure ([Print from the Wallet, section 2](./print-from-the-wallet.md#2-start-mimoto)).

It ends with `certify logs check: PASS`, and the exit status is 0:

```
PASS setup: Certify's /var/log/certify is the volume vc-stack_certify-logs_ait
start marker: <time>Z (Certify's clock); only lines stamped after it count
PASS A 1 (before the recreate): GET status list answered 200
PASS A 1: 1 new application-log line(s) for the fetch in certify.log
PASS A 1: 1 new access-log line(s) for the fetch in access_log.<date>.log
PASS A 2: Certify recreated and answering
PASS A 3 (after the recreate): GET status list answered 200
PASS A 3: a new application-log line for the second fetch
PASS A 3: a new access-log line for the second fetch
PASS A 3: the application log is still certify.log
PASS A 3: the access log is still access_log.<date>.log
PASS A 3: the lines from before the recreate are still there
PASS A 4: /actuator/logfile isn't served (404)
PASS A 4: /actuator/loggers isn't served (404)
PASS A 4: /actuator/health is served (UP, or Certify's request for authentication)
PASS B 1: issued one transcript to st120001 through Mimoto; sent the revoke and the restore (no HTTP error)
PASS B 2: one new LedgerUtils tokenSub line holds st120001
PASS B 3: one new claimed-index line names the new ledger row's list and index <n>
PASS B 4: two new access lines for POST /v1/certify/credentials/status
certify logs check: PASS
```

Without `--issue` it stops after A 4. A run that ends with `certify logs check: FAIL` failed, and its `FAIL` lines name the step. The check prints file names, counts and codes, never a logged line, because the lines name students. The transcript part B issues stays in Certify's ledger, active.

When something fails:

| What you see | Cause |
|---|---|
| `FAIL setup: no .env`, or `FAIL setup: <name> is not set in .env` | No `.env`, or it lacks the line: bring the stack up with `scripts/deploy.sh` first. |
| `FAIL setup: Certify doesn't answer .../.well-known/openid-credential-issuer` | Certify is down or still starting: `docker compose logs certify`. |
| `FAIL setup: Certify's /var/log/certify is 'not mounted', not the volume ...` | Certify was started from a `compose.certify.yaml` without the log volume: run `deploy.sh` again from this commit. A different volume name means `.env`'s `COMPOSE_PROJECT_NAME` or `INSTALLATION` isn't what the stack was started with. |
| `FAIL A 1: GET status list answered <code>` | Certify's `/v1/certify/credentials/status-list/` isn't reachable at `CERTIFY_PUBLIC_BASE_URL`. |
| `FAIL A 1: no new application-log line for the fetch` (and the same in A 3) | Certify isn't writing `certify.log`: `logging.file.name` or `logging.config` is missing from `certify-default.properties`, or `certify-logback.xml` isn't mounted, so Certify's jar's own logback config wins. |
| `FAIL A 1: no new access-log line for the fetch` | A `server.tomcat.accesslog.*` setting is missing. |
| `FAIL A 2: ...` | Compose couldn't recreate `certify` with `.env`'s `COMPOSE_FILE`, or Certify didn't come back within 5 minutes: `docker compose logs certify`. |
| `FAIL A 3: lines from before the recreate are gone`, or the new lines are in another file | The log folder isn't on the named volume, so the recreate started a new one. |
| `FAIL A 4: /actuator/logfile answered 200` (or `loggers`) | `management.endpoints.web.exposure.include` isn't `health`. |
| `FAIL A 4: /actuator/health answered 404` | The exposure leaves out `health`, or, on dev, the ingress doesn't forward `/v1/certify/actuator/`. |
| `FAIL B 1: issue, revoke and restore didn't run` | Mimoto or the local Keycloak isn't ready: run `./scripts/mimoto-up.sh`, then `./scripts/print-check.sh`, whose failure table in [Print from the Wallet](./print-from-the-wallet.md#when-something-fails) names the cause. |
| `FAIL B 2` or `FAIL B 3` with 2 or more lines | Another issue to the same student ran during the check: run it again alone. With 0 lines, a `logging.level` setting hides `LedgerUtils` or `DatabaseStatusListIndexProvider`. |
| `FAIL B 4: <n> new access lines ..., not 2` | Another status call ran during the check (the Portal, `revoke-check.sh`): run it again alone. |

### E. Running it on dev

What the logs need where Certify is deployed, and how to see each part working locally. How dev keeps, backs up or ships the logs is Jo's to design.

- **Nothing to set.** The settings are in `deploy/base/` and the volume in `compose.certify.yaml`, both in dev's sparse checkout. The first deploy of a commit that has them creates the volume `<COMPOSE_PROJECT_NAME>_certify-logs_<INSTALLATION>`, from dev's own `.env`, and Certify starts writing to it.
- **The console log is text now, not JSON.** Certify's jar carried kernel-keymanager's `logback.xml`, which logged JSON to the console. `certify-logback.xml` replaces it with Spring Boot's own config, so `docker compose logs certify` shows Spring Boot's text pattern. Anything on dev that parses Certify's console output must read text. Locally: `docker compose logs certify` shows text lines.
- **The access log's caller column depends on dev's ingress.** It holds the `X-Forwarded-For` chain as Traefik and certify-nginx build it; a load balancer or gateway in front of Traefik adds its own address, and may or may not pass on the caller's. Locally: a call to `http://issuer.localhost/v1/certify/.well-known/did.json` writes a line whose last column holds two addresses: the Docker network's gateway, which is how a call from the host reaches Traefik, then Traefik's.
- **Disk:** up to 1 GB of archives, plus the active `certify.log`, the access logs (about 110 bytes a call, 90 days), and Docker's 250 MB of console log. Locally: section B's `ls -l` shows the files and their sizes.
- **`wipe=true` deletes the logs**, since it runs `down -v`. Copy the volume first if its contents must outlive a wipe. Locally: `scripts/deploy.sh` runs `docker compose down -v` under `--wipe`.
- **Monitoring must not poll `/actuator/health` without a token**, or each poll writes a 15 KB stack trace and the cap deletes the oldest issue lines early. Locally: `curl -s http://issuer.localhost/v1/certify/actuator/health` answers `Full authentication is required`, and `certify.log` grows by a stack trace.
- **Who can read the files:** anyone who can run Docker on dev's host. They hold student data and callers' IP addresses for 90 days. Locally: section B's commands read them with no credential but Docker.
- **The check on dev:** run part A from dev's checkout, `./scripts/certify-logs-check.sh`, without `--issue`. It recreates Certify, so Certify is unavailable for about a minute. If dev's ingress doesn't forward `/v1/certify/actuator/`, A 4's health line fails while `logfile` and `loggers` pass; that is the ingress, not the logs.

Locally: part A prints `PASS`, and `docker volume ls` lists `vc-stack_certify-logs_ait`.

---

## 8. Troubleshooting Matrix

| Symptom | Root Cause | Fix |
|---|---|---|
| **Discovery endpoint returns 404** | Certify container still booting or failed DB connection | Check `docker compose logs database` and `docker compose logs template-sync`. |
| **`invalid_access_token`** | Certify cannot reach Keycloak or `iss` mismatch | Verify `AUTH_SERVER_JWKS_URL` in `.env` is reachable from within Docker and matches token `iss`. |
| **`no_record` on issuance** | Student ID not found in SIS Adapter | Verify the student ID exists: `curl http://.../student/{sub}/student-id`. |
| **`adapter_error` on issuance** | SIS Adapter response violates OpenAPI schema | Validate JSON response matches [`docs/contracts/adapter-openapi.yaml`](../contracts/adapter-openapi.yaml). |
| **`curl -sf` returns empty output** | `-s` (silent) and `-f` (fail) suppress error output and HTTP status codes | Run with `curl -i` or `curl -v` to see actual HTTP status code (e.g. 404, 500) and headers. |
| **FastAPI `{"detail": "Not Found"}`** | Requested path is not implemented in uvicorn service | Query `curl -s http://.../openapi.json \| jq .paths` to inspect available routes on the SIS VM. |
| **`docker compose logs service` empty** | Service in Compose is named `certify`, not `service` | Query the correct service name: `docker compose logs certify`. |
| **`POST .../credential` returns 500** | Missing request body on Spring `@RequestBody` | Pass JSON headers and body: `-H "Content-Type: application/json" -d '{}'`. |
| **Template Sync failed** | Database was not ready or credentials JSON syntax error | Check `docker compose logs template-sync`. Verify JSON files in `deploy/ait/certify/credentials/`. |
| **Signature verification fails** | Verifier cannot resolve `did:key` or schema mismatch | Ensure `CERTIFY_DID` in `.env` matches the key loaded in Certify's keystore. |
