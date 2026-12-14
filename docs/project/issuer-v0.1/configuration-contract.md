# Issuer platform v0.1 — configuration contract to infra

Status: draft of 2026-10-21, regrouped by deployment 2026-10-30, for the handover due 2026-11-20. Terms follow [`CONTEXT.md`](../../../CONTEXT.md). This is the deployment configuration of [`contracts.md`](contracts.md) section 6. It describes both installations; their values are the directories [`deploy/ait/`](../../../deploy/ait/README.md) and [`deploy/hackathon/`](../../../deploy/hackathon/README.md), and everything else it names is in the root Compose files, `deploy/base/`, `scripts/` and `.env.example`. Any later change to this page or to either directory goes to the infra team before it is applied.

Not yet handed to the infra team (record the date here when it happens, YYYY-MM-DD), with both `deploy/<name>/` directories.

The `Deployment` workflow (`.github/workflows/cd.yml`) runs `scripts/deploy.sh` on an environment's host ([Servers](#servers)). This page describes the Compose files that script runs.

How to read it: the deployments are defined by the root Compose files. `compose.yaml` includes `compose.database.yaml`, `compose.certify.yaml`, `compose.verify.yaml`, `compose.web-wallet.yaml`, `compose.trust.yaml` and `compose.traefik.yaml`, and adds `vc-lab` and its `renderer`. `compose.mock.yaml` holds the stand-in Keycloak, the mock Adapter, the Gateway and the Portal. `compose.mimoto.yaml` is a local-only overlay, `compose.traefik-tls.yaml` adds HTTPS to Traefik, and `compose.certify-build.yaml` builds the plugin jar. `.env`'s `COMPOSE_FILE` picks the files a host runs. A deployment's section says which files and services to deploy, what it needs from the other deployments, the Compose variables it reads, its services (images, environment, mounted files), and the fixtures a deployment replaces. Sections after the five are about all of them: the installations' values, the URLs credentials carry, the ingress allowlist and the start order.

| Deployment | Compose files | Holds |
|---|---|---|
| [Issuer](#issuer) | `compose.database.yaml`, `compose.certify.yaml`, `compose.trust.yaml` | Postgres, Certify, Certify's nginx, template-sync, the VDR and the VCGA |
| [Gateway](#gateway) | `compose.mock.yaml` (profile `portal-gateway`) | the Gateway (the optional Approval gate Certify's Data-provider plugin asks) |
| [Verify](#verify) | `compose.verify.yaml` | the verifier service, the Verify UI; their database is on the Issuer's Postgres |
| [Mock Adapter](#mock-adapter) | `compose.mock.yaml` | the mock Adapter |
| [Demo](#demo) | `compose.mock.yaml`, `compose.web-wallet.yaml`, `compose.traefik.yaml` (and `compose.traefik-tls.yaml`), `compose.yaml`'s own services, `compose.mimoto.yaml` | everything else: Keycloak, the Portal, Inji Web, Traefik, VC Lab and its renderer, Mimoto |

## The two asks

Both travel with this page. Each is a request to the infra team, made with the handover by 2026-11-20 and needed in place for both installations by 2026-12-18, the hackathon chain deadline.

1. **Stable public hostnames.** Thas asks for stable public hostnames for every URL in [URLs in credentials or fetched by verifiers](#urls-in-credentials-or-fetched-by-verifiers), per installation, from the first real issuance: Certify's public base URL, `CERTIFY_PUBLIC_BASE_URL` (it becomes the credential issuer and the host of every status-list URL), the VDR's base URL, `VDR_BASE_URL` (the host of the JSON-LD contexts), and the Authorization Server's issuer. A credential carries these URLs for life, so Dev and UAT credentials are throwaway because their URLs encode the environment.
2. **Signing-key custody.** Thas asks the infra team to hold the signing key of each Certify instance. Certify supports a PKCS12 keystore (today's local form: `scripts/deploy.sh` generates `local.p12` in `deploy/<name>/private_key/CERTIFY_PKCS12/`, Certify's keystore mount, when it is missing) or PKCS#11 (an HSM); the keystore path, type and password are `mosip.kernel.keymanager.hsm.*` in `deploy/base/certify-default.properties`, the type and password from `KEYSTORE_TYPE` and `KEYSTORE_PASS` in `.env`.

## Servers

Every server runs `scripts/deploy.sh <installation>` in a checkout of this repo, with its own `.env`. `.env`'s `COMPOSE_FILE` names the Compose files it runs: `.env.example` sets `compose.database.yaml:compose.certify.yaml`, and names `compose.yaml:compose.mock.yaml` as the full local stack. Every file runs in the Compose project `COMPOSE_PROJECT_NAME` (`vc-stack` in `.env.example`), and the networks and volumes carry that name, so files run in one project share the database, the volumes and the networks.

The `Deployment` workflow picks the environment from the ref, checks out only `deploy/<installation>`, `deploy/base`, `scripts` and `docker` beside the root files (a sparse checkout), and runs `scripts/deploy.sh <installation> --tag <tag>` (with `--wipe` when asked). When that fails it checks out the last verified commit and runs `scripts/deploy.sh` again.

| Environment | Ref | Server |
|---|---|---|
| dev | a `v*` tag, cut from `dev` by `scripts/release.sh` | The GCE VM issuer-dev (`issuer-dev-vm`) |
| uat | branch `uat`, by `scripts/release.sh promote uat` | The GCE VM issuer-uat (`issuer-uat-vm`) |
| production | branch `main`, by `scripts/release.sh promote main` | The campus VM `ait-itserv-vm` |

`compose.traefik-tls.yaml` gives the dev server's `COMPOSE_FILE` in its comment: `compose.database.yaml:compose.certify.yaml:compose.verify.yaml:compose.web-wallet.yaml:compose.traefik.yaml:compose.traefik-tls.yaml`. That list has no `compose.mock.yaml`, so no stand-in Keycloak, mock Adapter, Gateway or Portal. issuer-dev runs against infra's Keycloak (`AUTH_SERVER_*` set to it, [Authorization Server](#authorization-server)), and `CERTIFY_RECORD_URL` names infra's Adapter (`.env.example` gives the Dev and UAT URLs as comments).

transcript-demo is the demo server: the whole stack, with the stand-in Keycloak, for showing the journey end to end. Its host is `*.transcript-demo.ait-vc.dpi.ait.ac.th` (the infra team's). This repo records neither its `.env` nor the Compose files it runs.

The gate is set in `.env`. `MOSIP_CERTIFY_GATEWAY_ENABLED` and `MOSIP_CERTIFY_GATEWAY_URL` reach Certify's environment and win over the installation's properties; `.env.example` sets the gate off (`false` and `NO GATEWAY`). The Issuer then asks no Gateway and issues every record the Adapter serves to whoever may sign in at the Authorization Server. The Gateway itself runs only with Compose's `portal-gateway` profile (`docker compose --profile portal-gateway up -d`), which the Portal shares.

`scripts/deploy.sh` does, in order:

1. When `deploy/<installation>/private_key/CERTIFY_PKCS12/local.p12` is missing, generates it (`tools did --generate`). It then writes the keystore's `did:key` to `CERTIFY_DID` in `.env`, which a credential's issuer reads.
2. Checks `.env` with `scripts/check-env.sh`: every key of `.env.example` must be in `.env`, and its critical keys (among them `CERTIFY_PUBLIC_BASE_URL`, `AUTH_SERVER_ISSUER`, `AUTH_SERVER_JWKS_URL`, `CERTIFY_DID`, `CERTIFY_RECORD_URL`, `VDR_BASE_URL` and `CERTIFY_DB_PASSWORD`) must not be empty.
3. Writes `IMAGE_TAG` and `INSTALLATION` to `.env`, then pulls the images (`docker compose pull`), or builds them with `--build` (`scripts/build.sh`).
4. Runs `docker compose down`, or with `--wipe` `docker compose --profile '*' down -v`, then `docker compose up -d`.
5. Sets the Portal's database role ([The Portal's database role](#the-portals-database-role)).
6. Waits for Certify's issuer metadata at `CERTIFY_PUBLIC_BASE_URL`, then runs `scripts/smoke-test-certify.sh` against it: Certify's health, its DID document and keys, the issuer metadata and the status list. It issues no credential.

At every start `template-sync` writes the installation's credential configurations into Certify's database, with every context URL on `VDR_BASE_URL` and every `did_url` the keystore's `did:key` ([`template-sync`](#template-sync)).

Traefik (`compose.traefik.yaml`) is the ingress. It routes by host: each service with a Traefik router gets the host its `TRAEFIK_*_RULE` variable names, every path included. Certify's host, `TRAEFIK_CERTIFY_RULE`, goes to Certify's nginx, the Issuer's single entry point, and its hostname is the public base URL, `CERTIFY_PUBLIC_BASE_URL` in `.env`. [Issuer → Ingress the Issuer needs](#ingress-the-issuer-needs) lists the paths that must be public.

## Issuer

**Deploy:** `compose.database.yaml` (`database`), `compose.certify.yaml` (`certify`, `nginx`, `template-sync`) and `compose.trust.yaml` (`vdr`, `vcga`); `compose.yaml` includes all three.

The Issuer is the deployment of Certify and what it needs to sign: Postgres, Certify with the Data-provider plugin, Certify's nginx, template-sync, which writes the installation's credential configurations into Certify's database, and the static VDR and VCGA. The VDR serves the Issuer's JSON-LD contexts until the real VDR does. Certify depends only on `database` and `template-sync`, so `compose.database.yaml` and `compose.certify.yaml` run alone (`.env.example`'s `COMPOSE_FILE`). The same Postgres holds Verify's database, `inji_verify`. With the gate on, Certify's plugin calls the Gateway ([Gateway](#gateway)) on every credential request, so a request is refused with `gateway_error` unless the Gateway runs. With the gate off (`MOSIP_CERTIFY_GATEWAY_ENABLED=false` and `MOSIP_CERTIFY_GATEWAY_URL=NO GATEWAY` in `.env`, [Servers](#servers)), it calls no Gateway.

**Needs from the other deployments:**

- **The Authorization Server**: `AUTH_SERVER_ISSUER` and `AUTH_SERVER_JWKS_URL` in `.env` ([Authorization Server](#authorization-server)). The stand-in is Keycloak in Demo; issuer-dev uses infra's Keycloak.
- **The Adapter**: `CERTIFY_RECORD_URL`, the whole URL of the student's record with `{sub}` where the plugin puts the token's `sub` (for the SIS Adapter, `.../student/{sub}/transcript`). `.env.example` sets the Mock Adapter's through Traefik, `http://adapter.localhost/student/{sub}/transcript` ([Mock Adapter](#mock-adapter)). A URL that is not `http(s)` or holds no `{sub}` stops Certify at startup; with no Adapter answer, the Issuer fails with `adapter_error`.
- **The Gateway** ([Gateway](#gateway)), with the gate on only: `MOSIP_CERTIFY_GATEWAY_URL`, or the properties' `http://gateway:8000` when `.env` leaves it empty. The plugin asks its `POST /evaluations` before it fetches a record; with no Gateway answer, the Issuer fails closed with `gateway_error`.
- **The Gateway token**, with the gate on only: the plugin's `mosip.certify.gateway.auth-token` (in the Issuer) equals the Gateway's `GATEWAY_AUTH_TOKEN`, and no other deployment holds it.
- **URLs**: `CERTIFY_PUBLIC_BASE_URL`, the hostname of the ingress in front of Certify, and `VDR_BASE_URL`, the VDR's, which template-sync writes into every context URL. Nothing from Verify.

Certify is on `certify-network` only. It reaches the Adapter and the Gateway, which are on `mock-network`, as a browser does: its `extra_hosts` map `adapter.localhost`, `gateway.localhost` and the other `*.localhost` names to the host, where Traefik answers them.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `database` | Postgres: Certify's database and Verify's | `postgres:15` | yes |
| `certify` | Inji Certify, with the Data-provider plugin in the image | `${CERTIFY_IMAGE:-ghcr.io/mosip-asia/ait-certify:${IMAGE_TAG}}`, built from `docker/Dockerfile.certify` | yes |
| `nginx` | Certify's nginx (network aliases `certify-nginx` and `issuer`) | `nginx:stable` | yes |
| `template-sync` | Writes the credential configurations into Certify's database, then exits | `ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG}`, built from `docker/Dockerfile.ait-vc` | yes |
| `vdr` | The static mock VDR (JSON-LD contexts, templates, assets) | `nginx:stable` | yes |
| `vcga` | The static VCGA (issuer registry, trusted verifiers) | `nginx:stable` | yes |

Stock images are pinned by tag as committed; `nginx:stable` and `postgres:15` are moving tags, which infra may pin by digest.

Where the images come from: CI (`.github/workflows/ci.yml`, on a `v*` tag or by hand) builds the images Thas builds with `scripts/build.sh` and pushes them to GHCR, tagged with the tag: `ait-certify` (Certify with the plugin), `ait-verify-ui`, `ait-vc` (the Gateway, the Portal, template-sync, VC Lab and the tools; also tagged `ait-vc-lab` and `ait-certify-template-sync`), `ait-renderer` and `ait-mimoto`. Run by hand, it pushes only when its `push` input is on (the default). `scripts/deploy.sh` pulls them for `IMAGE_TAG`, or builds them from the checkout with `--build`. The mock Adapter has no image name: Compose builds it from `mock/adapter/Dockerfile`.

### Compose variables

Compose substitutes these from `.env`, which a server copies from `.env.example` and `scripts/check-env.sh` checks. `.env.example`'s value is the local default.

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | every network and volume name | `vc-stack` | the project its files share |
| `INSTALLATION` | every per-installation mount and volume name | `ait` | `ait` or `hackathon`; `scripts/deploy.sh` writes it from its argument |
| `IMAGE_TAG` | `certify` and `template-sync`'s images | `latest` | the release tag; `scripts/deploy.sh --tag` writes it |
| `CERTIFY_IMAGE` | `certify`'s image, over `ghcr.io/mosip-asia/ait-certify:${IMAGE_TAG}` | not in `.env.example` | another Certify image, if any |
| `POSTGRES_USER` | `database`, `template-sync` | `postgres` | the superuser |
| `POSTGRES_PASSWORD` | `database`, `template-sync` | `postgres` | a password of its own ([Fixtures to replace](#fixtures-to-replace)) |
| `CERTIFY_DB_PASSWORD` | `database`, where `scripts/deploy.sh` sets it on the Portal's role `certify_reader` ([The Portal's database role](#the-portals-database-role)) | `certify_reader_local` | a password of its own; required: `scripts/check-env.sh` fails the deploy without it |
| `CERTIFY_PUBLIC_BASE_URL` | `certify` (`mosip_certify_domain_url`: the credential issuer, the status-list URLs, an allowed audience) | `http://issuer.localhost` | Certify's public base URL: the ingress's hostname (ask 1, [URLs](#urls-in-credentials-or-fetched-by-verifiers)) |
| `CERTIFY_DID` | `certify` (the properties' `did-url`: a credential's issuer, `did.json`'s id) | a placeholder `did:key`, until `scripts/deploy.sh` writes the keystore's | nothing: `scripts/deploy.sh` writes it at every run |
| `CERTIFY_RECORD_URL` | `certify` (the properties' `mosip.certify.adapter.record-url`, the record URL with `{sub}`) | `http://adapter.localhost/student/{sub}/transcript`, the Mock Adapter through Traefik | the SIS Adapter's `.../student/{sub}/transcript`; required |
| `KEYSTORE_TYPE` | `certify` (`mosip.kernel.keymanager.hsm.keystore-type`) | `PKCS12` | `PKCS11` for an HSM (ask 2) |
| `KEYSTORE_PASS` | `certify` (`mosip.kernel.keymanager.hsm.keystore-pass`) | `local` | the keystore's own password (ask 2) |
| `MOSIP_CERTIFY_GATEWAY_ENABLED` | `certify` (the plugin's switch, `mosip.certify.gateway.enabled`, over the properties' `true`) | `false`, the gate off | `true` to run with the Gateway |
| `MOSIP_CERTIFY_GATEWAY_URL` | `certify` (`mosip.certify.gateway.url`, over the properties' `http://gateway:8000`) | `NO GATEWAY` | `NO GATEWAY` with the gate off, or the Gateway's `http(s)` URL with it on |
| `AUTH_SERVER_ISSUER` | `certify` (the properties' authorization URL and issuer URI) | `https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev` | the environment's Authorization Server (ask 1); required |
| `AUTH_SERVER_JWKS_URL` | `certify` (the properties' JWK set URI) | `http://service:8090/v1/certify/.well-known/jwks.json` | the environment's Authorization Server; required |
| `VDR_BASE_URL` | `template-sync` (every context and asset URL of the credential configurations) | `http://vdr.localhost` | the VDR's public hostname (ask 1); required |
| `TRAEFIK_CERTIFY_RULE` | `nginx`'s Traefik router | ``Host(`issuer.localhost`)`` | the host of `CERTIFY_PUBLIC_BASE_URL` |
| `TRAEFIK_VDR_RULE` | `vdr`'s Traefik router | ``Host(`vdr.localhost`)`` | the host of `VDR_BASE_URL` |
| `TRAEFIK_VCGA_RULE` | `vcga`'s Traefik router | ``Host(`vcga.localhost`)`` | the VCGA's host |

### Authorization Server

Certify reads two settings, `AUTH_SERVER_ISSUER` and `AUTH_SERVER_JWKS_URL`, from `.env`; both are critical for `scripts/check-env.sh`. The installation's properties map them to `mosip.certify.authorization.url`, `mosip.certify.authn.issuer-uri` and `mosip.certify.authn.jwk-set-uri`. Certify reads no wallet client.

What an installation's Portal trusts is five settings in `deploy/<name>/authorization-server.env`, which Compose reads as an `env_file` of `demo-app` only. Each line is `KEY=${KEY:-<stand-in value>}`: an environment that sets the variable in `.env` wins, and one that does not gets the installation's stand-in Keycloak realm. Pointing an installation at another server, infra's Keycloak on issuer-dev or the campus realm, is setting the variables in `.env`; no file changes. The stand-in values follow `KEYCLOAK_DOCKER_AUTH_SERVER`, `KEYCLOAK_INTERNAL_BASE_URL` and `KEYCLOAK_PUBLIC_BASE_URL` (each `http://auth.localhost` in `.env.example` and in the file's own fallback).

| Setting | Read by | `ait` stand-in | `hackathon` stand-in | Another environment |
|---|---|---|---|---|
| `AUTH_SERVER_ISSUER` | Certify (`mosip.certify.authorization.url`, `mosip.certify.authn.issuer-uri`, so its metadata's `authorization_servers`); the phone metadata's rewrite | `http://auth.localhost/realms/ait` | `http://auth.localhost/realms/hackathon` | The server's issuer, exactly as its tokens carry `iss` |
| `AUTH_SERVER_JWKS_URL` | Certify (`mosip.certify.authn.jwk-set-uri`) | `http://auth.localhost/realms/ait/protocol/openid-connect/certs` | `http://auth.localhost/realms/hackathon/protocol/openid-connect/certs` | The server's JWKS URL, reachable from Certify |
| `AUTH_SERVER_TOKEN_ENDPOINT` | Mimoto's issuer list (`authorization_audience`, `proxy_token_endpoint`), rendered by `src/tools/render_mimoto_issuers_config.py` | `http://auth.localhost/realms/ait/protocol/openid-connect/token` | `http://auth.localhost/realms/hackathon/protocol/openid-connect/token` | The server's token endpoint |
| `AUTH_SERVER_PUBLIC_URL` | The Portal's sign-out link; the phone metadata | `http://auth.localhost/realms/ait` | `http://auth.localhost/realms/hackathon` | The issuer as a browser reaches it; for a server with one public name, the issuer itself |
| `AUTH_SERVER_WALLET_CLIENT_ID` | Mimoto's issuer list (`client_id`); the Portal's sign-out link | `wallet-demo` | `wallet-demo` | The client the server registers for the wallet |

Certify reads only the issuer and the JWKS URL, and only from `.env`; the file's values reach the Portal ([Demo](#demo)). `.env.example` sets `AUTH_SERVER_ISSUER`, `AUTH_SERVER_JWKS_URL` and `AUTH_SERVER_WALLET_CLIENT_ID`, so those win over the file's stand-in values wherever `.env` is copied from it. The stand-in `keycloak` in Demo keeps running whichever server is configured.

### Plugin jar

- **One generic artifact**, `issuer-data-provider-plugin.jar`, built from `src/issuer/` against `io.inji.certify:certify-integration-api:0.14.0` (Java 21, every dependency `provided`, so the jar carries one class). The same jar serves every installation; ten keys in the installation's Certify properties configure it: the plugin selection and scan package, `mosip.certify.adapter.record-url` (from `CERTIFY_RECORD_URL`, an `http(s)` URL holding `{sub}`) and its two timeouts, the switch `mosip.certify.gateway.enabled`, and the Gateway's URL, token and two timeouts. The switch is required, `true` or `false`: with `true` the URL is an `http(s)` URL and the token is required; with `false` the URL is the literal `NO GATEWAY` and the token and timeouts are not read. A missing, non-boolean or contradictory setting stops Certify at startup. Certify's log names the setting: `IssuerDataProviderPlugin selected: gateway.enabled=<true|false>, Gateway <URL or NO GATEWAY>, Adapter <URL>`.
- **How infra receives it**: inside the image. `docker/Dockerfile.certify` builds the jar and copies it into `injistack/inji-certify-with-plugins:0.14.0` at `/home/inji/additional_jars/issuer-data-provider-plugin.jar`, which CI publishes as `ghcr.io/mosip-asia/ait-certify:<tag>`. CI also uploads the jar as the workflow artifact `issuer-data-provider-plugin-<commit sha>` and, for a `v*` tag, attaches it to the GitHub release. The same jar can be built from the commit: `docker compose -f compose.certify-build.yaml run --rm plugin-builder` writes `src/issuer/target/issuer-data-provider-plugin.jar`.
- **Mount**: none in Compose. A deployment that mounts its own jar mounts a single file, read-only, at `/home/inji/additional_jars/issuer-data-provider-plugin.jar`, never the directory, which would hide the four jars bundled in the image. A changed jar needs a new image, or the file, and Certify recreated. (The spec wrote `/home/mosip/additional_jars/`; the image's path is `/home/inji/`.)

### Ingress the Issuer needs

The Issuer's public paths are on two hosts, both through Traefik: Certify's (`TRAEFIK_CERTIFY_RULE`, to `nginx`) and the VDR's (`TRAEFIK_VDR_RULE`, to `vdr`). Everything else stays internal: in stock Certify the management, ledger-search, status and credential-configuration APIs are unauthenticated, and Certify's nginx forwards every `/v1/certify/` path to Certify, so the ingress, not the nginx, does the blocking. Traefik's router for Certify's host passes every path today.

| Path | Routes to | Why it is public |
|---|---|---|
| `/.well-known/openid-credential-issuer`, `/.well-known/did.json` | `nginx` (port 80), on Certify's host | Wallets fetch the issuer metadata; the issuer's DID document is here |
| `/v1/certify/.well-known/`, `/v1/certify/issuance/` | `nginx`, on Certify's host | The OpenID4VCI endpoints wallets call |
| `GET /v1/certify/credentials/status-list/` | `nginx`, on Certify's host | Verifiers fetch the status list |
| `/contexts/` | `vdr` (port 80), on the VDR's host | Verifiers fetch the JSON-LD contexts |

`deploy/base/certify-nginx.conf` also proxies `/contexts/` and `/assets/` to `vdr:80`. `vdr` is on `trust-network` and Certify's nginx on `certify-network` only, so in Compose those two routes don't reach it.

### `database`

On `certify-network` and `verifier-network`, as `database` on both. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_USER` | | environment | `postgres` in `.env.example`, the superuser Certify, template-sync and Verify use today |
| env | `POSTGRES_PASSWORD` | | environment | Secret, `postgres` in `.env.example`, test-only ([Fixtures to replace](#fixtures-to-replace)) |
| env | `CERTIFY_DB_PASSWORD` | | environment | The password of the Portal's read-only role `certify_reader`, which `scripts/deploy.sh` sets from this container at every run ([The Portal's database role](#the-portals-database-role)) |
| mount | `/docker-entrypoint-initdb.d/01_certify_init.sql` | `deploy/base/certify_init.sql` | shared | Certify's database `inji_certify` and its schema; runs on an empty data directory only |
| mount | `/docker-entrypoint-initdb.d/02_verify_init.sql` | `deploy/base/verify_init.sql` | shared | Verify's database `inji_verify`; runs on an empty data directory only |
| mount | `/var/lib/postgresql/data` | `issuer-db` | installation | The named volume holding both databases, Certify's signing-key rows included (`certify.key_alias`, `certify.key_store`) |

The data lives in the named volume `issuer-db`, named `${COMPOSE_PROJECT_NAME}_issuer-db_${INSTALLATION}` (`vc-stack_issuer-db_ait` on the local `ait` stack), so a redeploy, or a `down` then `up`, keeps it. `scripts/deploy.sh --wipe` removes it. The key is in two places: this volume's `key_alias` and `key_store` rows, and the keystore `deploy/<name>/private_key/CERTIFY_PKCS12/local.p12`, a bind-mounted directory (git-ignored) that `--wipe` leaves in place. No init script seeds `credential_config`: `template-sync` writes its rows at every start. `deploy/<name>/certify/certify_seed.sql` is the same rows as SQL (`certify-template-sync --generate-sql`), and no Compose file mounts it.

### `certify`

Runs as `root`, with `host.docker.internal` and the `*.localhost` names (`vdr`, `vcga`, `issuer`, `verifier`, `wallet`, `auth`, `adapter`, `gateway`) mapped to the host. On `certify-network`, as `certify` and `service`. It starts once `database` is healthy and `template-sync` has finished. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `active_profile_env` | | shared | `default, installation`: loads `certify-default.properties` and the installation's `certify-installation.properties` |
| env | `AUTH_SERVER_ISSUER` | | environment | The properties' authorization URL and issuer URI |
| env | `AUTH_SERVER_JWKS_URL` | | environment | The properties' JWK set URI |
| env | `CERTIFY_DID` | | environment | The properties' `did-url`, Certify's DID (a credential's issuer, `did.json`'s id): the keystore's `did:key`, which `scripts/deploy.sh` writes to `.env` |
| env | `CERTIFY_RECORD_URL` | | environment | The properties' `mosip.certify.adapter.record-url` |
| env | `container_user` | | shared | `mosip` |
| env | `download_hsm_client` | | shared | `false`; a PKCS#11 deployment changes it (ask 2) |
| env | `enable_certify_artifactory` | | shared | `false`: configuration from the mounts, nothing downloaded |
| env | `KEYSTORE_TYPE` | | environment | The keystore type, `PKCS12` or `PKCS11` (ask 2) |
| env | `KEYSTORE_PASS` | | environment | Secret: the keystore's password (ask 2) |
| env | `MOSIP_CERTIFY_GATEWAY_ENABLED` | | environment | The plugin's switch over the properties' `true` |
| env | `MOSIP_CERTIFY_GATEWAY_URL` | | environment | The Gateway's URL over the properties' `http://gateway:8000`; `NO GATEWAY` with the gate off |
| env | `mosip_certify_domain_url` | | environment | From `CERTIFY_PUBLIC_BASE_URL`: the credential issuer and the host of every status-list URL |
| env | `SPRING_CONFIG_LOCATION` | | shared | `/home/mosip/config/` |
| env | `SPRING_CONFIG_NAME` | | shared | `certify` |
| mount | `/home/mosip/config/certify-default.properties` | `deploy/base/certify-default.properties` | shared | Base settings: database, keystore (path; type and password from the environment), cache, logs |
| mount | `/home/mosip/config/certify-logback.xml` | `deploy/base/certify-logback.xml` | shared | Certify's logging config, Spring Boot's own and nothing added ([Certify's logs](#certifys-logs)) |
| mount | `/home/mosip/config/certify-installation.properties` | `deploy/<name>/certify/certify-installation.properties` | installation | The per-instance properties: the Authorization Server keys read from the settings (authorization URL, issuer URI, JWK set URI), the allowed audiences (the in-network credential endpoints and `<CERTIFY_PUBLIC_BASE_URL>/v1/certify/issuance/credential`), the plugin's ten keys including the switch and the Gateway token, the issuer display, `did-url`, the indexed mappings (the plugin's trace keys `tokenSub` and `tokenClientId` among them) |
| mount | `/home/inji/CERTIFY_PKCS12` | `deploy/<name>/private_key/CERTIFY_PKCS12` | installation | The keystore directory, holding `local.p12`, the signing key, which `scripts/deploy.sh` generates when it is missing (git-ignored; ask 2) |
| mount | `/home/mosip/config/vp_request_config.json` | `deploy/<name>/certify/vp_request_config.json` | installation | Stock Certify file |
| mount | `/var/log/certify` | `certify-logs` | installation | The named volume holding the application log and Tomcat's access log ([Certify's logs](#certifys-logs)) |

### `nginx`

Certify's nginx. On `certify-network`, as `certify-nginx` and `issuer`. It serves Certify's public paths and its own `vp_request_config.json`. Traefik routes `TRAEFIK_CERTIFY_RULE`'s host to it on port 80. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/etc/nginx/conf.d/default.conf` | `deploy/base/certify-nginx.conf` | shared | Routes `/v1/certify/`, `/.well-known/did.json` and `/.well-known/openid-credential-issuer` to Certify, `/contexts/` and `/assets/` to `vdr`, and `/vp_request_config.json` to the file below. Its access log records `Authorization` headers (format `authdebug`), which a deployment drops |
| mount | `/config/server/vp_request_config.json` | `deploy/<name>/certify/vp_request_config.json` | installation | Read-only; Certify's `mosip.certify.vp-request.config-file-url` |

The Portal calls it in the network, as `certify-nginx`; `scripts/deploy.sh` and `scripts/smoke-test-certify.sh` call it through Traefik. Never public beyond the paths of [Ingress the Issuer needs](#ingress-the-issuer-needs): `/v1/certify/` forwards every Certify API.

### `template-sync`

Runs `certify-template-sync --apply` once at every start, after `database` is healthy and before Certify, then exits (`restart: "no"`). It writes one `credential_config` row per file of the installation's `certify/credentials/`, inserting or updating, with `${VDR_BASE_URL}`, `${CDN_BASE_URL}` and `${CERTIFY_DID}` filled in and every `http://vdr.localhost` or `http://cdn.localhost` address rewritten to `VDR_BASE_URL`. Compose passes it no `CERTIFY_DID`, so it reads the `did:key` from the keystore mount (`compose.mimoto.yaml` passes `CERTIFY_DID` to it for the local Mimoto overlay).

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_HOST` | | shared | `database` |
| env | `POSTGRES_PORT` | | shared | `5432` |
| env | `POSTGRES_USER` | | environment | The superuser |
| env | `POSTGRES_PASSWORD` | | environment | Secret, test-only |
| env | `POSTGRES_DB` | | shared | `inji_certify` |
| env | `VDR_BASE_URL` | | environment | The host of every context and asset URL it writes |
| mount | `/app/config/credentials` | `deploy/<name>/certify/credentials` | installation | Read-only; one credential configuration per file |
| mount | `/app/keys/CERTIFY_PKCS12` | `deploy/<name>/private_key/CERTIFY_PKCS12` | installation | Read-only; the keystore it reads the `did:key` from |
| env | `CERTIFY_DID` | | environment | `compose.mimoto.yaml` only: the `did:key` it writes into `did_url`, instead of reading the keystore |

### `vdr`

On `trust-network`, as `vdr`. Traefik routes `TRAEFIK_VDR_RULE`'s host to it on port 80. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/etc/nginx/conf.d/default.conf` | `deploy/base/vdr-nginx.conf` | shared | Read-only; serves `/contexts/`, `/templates/`, `/assets/` and `/base-assets/` |
| mount | `/usr/share/nginx/html/contexts` | `deploy/<name>/vdr/contexts` | installation | Read-only; the installation's JSON-LD contexts, served under `/contexts/` |
| mount | `/usr/share/nginx/html/templates` | `deploy/<name>/vdr/templates` | installation | Read-only; the print templates, served under `/templates/` |
| mount | `/usr/share/nginx/html/assets` | `deploy/<name>/vdr/assets` | installation | Read-only; the installation's brand assets |
| mount | `/usr/share/nginx/html/base-assets` | `deploy/base/vdr/assets` | shared | Read-only; the shared brand assets |
| mount | `/usr/share/nginx/html/templates/mimoto-issuers-config.json` | `deploy/<name>/vcga/issuers.json` | installation | `compose.mimoto.yaml` only, read-only: Mimoto's issuer list, fetched from the VDR |
| mount | `/usr/share/nginx/html/templates/mimoto-trusted-verifiers.json` | `deploy/base/vcga/trusted-verifiers.json` | shared | `compose.mimoto.yaml` only, read-only: Mimoto's trusted verifiers |
| mount | `/usr/share/nginx/html/templates/mosip-cbeff.xsd` | `deploy/base/mosip-cbeff.xsd` | shared | `compose.mimoto.yaml` only, read-only: the CBEFF schema Mimoto fetches |

### `vcga`

On `trust-network`, as `vcga`. Traefik routes `TRAEFIK_VCGA_RULE`'s host to it on port 80; Inji Web's nginx proxies `/v1/mimoto/` and `/vcga/` to it. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/etc/nginx/conf.d/default.conf` | `deploy/base/vcga-nginx.conf` | shared | Read-only; serves the issuer list, the trusted verifiers and the trusted VCGAs |
| mount | `/usr/share/nginx/html/vcga` | `deploy/<name>/vcga` | installation | Read-only; the installation's `issuers.json` |
| mount | `/usr/share/nginx/html/base-vcga` | `deploy/base/vcga` | shared | Read-only; `trusted-verifiers.json`, `trusted-vcgas.json`, `issuers-mobile.json` |

### Cache and scaling

One pod per Certify instance, because two things live in the pod. The cache: with `spring.cache.type=simple`, as committed in `certify-default.properties`, Certify keeps issuance state in the pod's memory, not shared between pods. The keystore: with PKCS12, Certify reads `local.p12` from its keystore mount (`/home/inji/CERTIFY_PKCS12`, from `deploy/<name>/private_key/CERTIFY_PKCS12`), so a pod with its own keystore signs with a different key and `did:key`. If infra scales Certify, both move out of the pod: the cache to Redis (`spring.cache.type=redis` and the `spring.data.redis.*` keys of the same file, today placeholders; Compose runs no Redis), and the keystore to one file every pod of the instance mounts, or to an HSM through PKCS#11 (ask 2). The Gateway keeps no state in memory.

A second Certify instance (another token issuer or data-provider plugin) is a second `certify` and `nginx` pair with its own properties file; this chain runs one instance per installation.

### Status-list job

Certify publishes revokes and restores to Verifiers in a scheduled job, not when the status call is made ([VC revocation](../../concepts/vc-revocation.md)). Its settings are Certify properties. Neither `deploy/base/certify-default.properties` nor any Installation's `deploy/<name>/certify/certify-installation.properties` sets them, so Certify 0.14.0's defaults apply.

| Property | Default | What it does |
|---|---|---|
| `mosip.certify.batch.status-list-update.cron-expression` | `0 0/1 * * * *` | When the job runs (Spring cron, seconds first): every minute at second 0. A revoke or restore reaches Verifiers 0 to 60 seconds after it is sent |
| `mosip.certify.batch.status-list-update.lock-at-least-for` | `50s` | How long the job's ShedLock lock stays held from the start of a run, however short the run. A run scheduled while it is held is skipped |
| `mosip.certify.batch.status-list-update.lock-at-most-for` | `50m` | How long the lock stays held at most, for a run that never finishes |

A faster schedule needs both the cron expression and `lock-at-least-for` changed: with the default lock, a run scheduled less than 50 seconds after the previous one starts is skipped.

### Certify's logs

Certify writes its application log and Tomcat's access log to files on a volume, as well as its log to the console ([Certify's logs](../../guides/day-0-certify.md#7-certifys-logs): where they are, how to read them, what they can and can't say, and the check). The settings are in `deploy/base/certify-default.properties`, the same for every Installation, and nothing is set per environment.

| Property | Value | What it does |
|---|---|---|
| `logging.config` | `/home/mosip/config/certify-logback.xml` | `deploy/base/certify-logback.xml`, mounted beside the properties: it includes Spring Boot's own `base.xml` and nothing else. Without it, the `logback.xml` inside Certify's jar (kernel-keymanager's: JSON, console only) wins, and every `logging.*` property below is ignored. The console log is Spring Boot's text pattern, not JSON |
| `logging.file.name` | `/var/log/certify/certify.log` | The application log, on the volume. The console log stays on |
| `logging.logback.rollingpolicy.max-history` | `90` | Archives older than 90 days are deleted |
| `logging.logback.rollingpolicy.total-size-cap` | `1GB` | Archives past 1 GB in total are deleted, oldest first. The active file comes on top of it |
| `logging.level.io.mosip.kernel.keymanagerservice.service.impl.KeymanagerServiceImpl` | `WARN` | At INFO the key manager logs every read of the signing key with the whole key-store row, `privateKey` included. WARN keeps its warnings and errors only |
| `server.tomcat.accesslog.enabled` | `true` | Tomcat's access log: one line per call to Certify |
| `server.tomcat.accesslog.pattern` | `%h %l %u %t "%r" %s %b "%{X-Forwarded-For}i"` | Tomcat's common pattern plus the `X-Forwarded-For` chain. `%h` is always certify-nginx; the chain names the caller, then Traefik |
| `server.tomcat.accesslog.directory` | `/var/log/certify` | On the volume |
| `server.tomcat.accesslog.max-days` | `90` | Files older than 90 days are deleted. There is no size cap |
| `server.tomcat.accesslog.buffered` | `false` | A line is on disk when the call returns |
| `management.endpoints.web.exposure.include` | `health` | The actuator serves only health: not `/actuator/logfile`, which would serve the log file, nor `/actuator/loggers`, which could switch the issue lines off |
| `management.endpoint.env.show-values` | `NEVER` | The env endpoint, if ever exposed, masks every value |

Every other class logs at INFO, so `LedgerUtils` and `DatabaseStatusListIndexProvider` do. Their lines at issue are the log of who was issued which credential.

In `compose.certify.yaml`:

- **The volume** `certify-logs`, named `${COMPOSE_PROJECT_NAME}_certify-logs_${INSTALLATION}` like the database's and mounted at `/var/log/certify`. Every Compose entry point reaches the same volume, and two Installations on one host never share one. `deploy.sh --wipe` deletes it with the database. Certify writes it as `root`, since the image's own user can't write to a new volume.
- **Docker's log limits** on `certify`: `logging: {driver: json-file, options: {max-size: 50m, max-file: "5"}}`, so Docker's copy of the console log stays under 250 MB.

### Fixtures to replace

Every committed value below is a local or CI fixture; a deployment replaces each one.

| Fixture | Where it is read | Committed value |
|---|---|---|
| Postgres superuser password | `database` and `template-sync` (`POSTGRES_PASSWORD`, from `.env`), Certify (`spring.datasource.password` in `certify-default.properties`), Verify (`DATABASE_PASSWORD` in `compose.verify.yaml`) | `postgres` |
| The Portal's database role's password | `database` and `demo-app` (`CERTIFY_DB_PASSWORD`, from `.env`) | `certify_reader_local` in `.env.example` |
| Certify's keystore password | Certify, `mosip.kernel.keymanager.hsm.keystore-pass` in `certify-default.properties`, from `KEYSTORE_PASS` in `.env`, for the keystore in `deploy/<name>/private_key/CERTIFY_PKCS12/` (ask 2) | `local` |
| Certify's Redis password | Certify, `spring.data.redis.password` in `certify-default.properties`, read only if the deployment scales Certify with Redis (`spring.cache.type=redis`); the committed `spring.cache.type=simple` never connects, and Compose runs no Redis | `redis` |
| The credential configurations | `deploy/<name>/certify/credentials/*.json`, through `template-sync`: their context and asset URLs are the local `http://vdr.localhost/...`, which template-sync rewrites to `VDR_BASE_URL`, and their `did_url` is `${CERTIFY_DID}` ([URLs](#urls-in-credentials-or-fetched-by-verifiers)) | Local URLs |
| The mock VDR | `vdr`, the static contexts in `deploy/<name>/vdr/`, until Jo's VDR | `deploy/<name>/vdr/contexts/` |
| Development modes | Certify's nginx's `Authorization` logging | On |

## Gateway

**Deploy:** `compose.mock.yaml` (`gateway`). It runs only with the Compose profile `portal-gateway`, which the Portal shares.

The Gateway is the optional Approval gate: with the gate on, Certify's Data-provider plugin asks its `POST /evaluations` before it fetches a record (`contracts.md` section 2a). It is its own service under a profile, so a stack without it leaves the profile off. It is on `mock-network`.

**Needs from the other deployments:**

- **The Adapter**: `GATEWAY_ELIGIBILITY_URL`, the whole URL of the student's eligibility with `{sub}` where the Gateway puts the request's `sub`, set per environment in `.env`: infra's Adapter once it serves eligibility, which it does not yet. The installation's `gateway.env` defaults it to the Mock Adapter's, `http://adapter:8000/student/{sub}/eligibility`, on `mock-network`. A URL that is not `http(s)` or holds no `{sub}` stops the Gateway at startup; with no Adapter answer, the Gateway answers `502 gateway_error`.
- **The Gateway token** is shared with the Issuer: `GATEWAY_AUTH_TOKEN` equals the plugin's `mosip.certify.gateway.auth-token`, which Certify holds. Nothing else holds it.
- **The Authorization Server and URLs**: neither.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `gateway` | The Gateway (checklist runner) | `ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG}`, built from `docker/Dockerfile.ait-vc` | yes |

### Compose variables

Compose substitutes these from `.env`, in the Compose file and in the installation's `gateway.env`.

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | `compose.mock.yaml`'s project and network names | `vc-stack` | the project its files share |
| `INSTALLATION` | the `gateway.env` path | `ait` | `ait` or `hackathon` |
| `IMAGE_TAG` | `gateway`'s image | `latest` | the release tag |
| `GATEWAY_ELIGIBILITY_URL` | `gateway`, through `gateway.env` | not in `.env.example`: `gateway.env`'s `http://adapter:8000/student/{sub}/eligibility`, the Mock Adapter | infra's Adapter's eligibility URL, once it serves one |
| `TRAEFIK_GATEWAY_RULE` | `gateway`'s Traefik router | ``Host(`gateway.localhost`)`` | the Gateway's host, if it has one |

### `gateway`

Runs `uvicorn gateway.main:from_env --factory` on port 8000, with `host.docker.internal` and some `*.localhost` names mapped to the host. No host port; reached as `http://gateway:8000` on `mock-network`, and through Traefik as `TRAEFIK_GATEWAY_RULE`'s host. Its startup touches nothing external.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env_file | `deploy/<name>/gateway.env` | | installation | The Gateway's three settings below |
| env | `GATEWAY_ENABLED_SCOPES` | | installation | Space-separated scopes the Gateway serves |
| env | `GATEWAY_ELIGIBILITY_URL` | | environment | The Mock Adapter's `http://adapter:8000/student/{sub}/eligibility` unless `.env` sets it; infra's Adapter's when the Mock Adapter is dropped (`contracts.md` section 2b) |
| env | `GATEWAY_AUTH_TOKEN` | | installation | Secret: equals the plugin's `mosip.certify.gateway.auth-token` |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| The Gateway's shared bearer token | The Gateway, `GATEWAY_AUTH_TOKEN` in `gateway.env`; Certify's plugin, `mosip.certify.gateway.auth-token` in `certify-installation.properties`. Both must be equal; one per installation | `dev-only-<name>-gateway-token` |

## Verify

**Deploy:** `compose.verify.yaml` (`verify-ui`, `verify`), with `compose.database.yaml`, whose `database` holds Verify's database.

Inji Verify: the verifier service and the Verify UI, on `verifier-network`. Its database, `inji_verify`, is on the Issuer's Postgres ([`database`](#database)), and `verify` waits for `database` to be healthy, so Verify runs with `compose.database.yaml`.

**Needs from the other deployments:**

- **The database**: `database` on `verifier-network`, the Issuer's Postgres, with `inji_verify` created by `deploy/base/verify_init.sql`.
- **URLs**: the service fetches what a credential names, the JSON-LD contexts (`<VDR_BASE_URL>/contexts/`) and the status list (`<CERTIFY_PUBLIC_BASE_URL>/v1/certify/credentials/status-list/`), so it must reach both hostnames. Locally it resolves `host.docker.internal` and the `*.localhost` names to the host, where Traefik answers them.
- **The Authorization Server and the Gateway token**: neither.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `verify-ui` | Verify UI (Inji Verify, AIT-themed) | `ghcr.io/mosip-asia/ait-verify-ui:${IMAGE_TAG}`, built from `src/verifier/Dockerfile` | yes |
| `verify` | Verifier service (Inji Verify) | `injistack/inji-verify-service:0.17.0` | yes |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | `compose.verify.yaml`'s network names | `vc-stack` | the project its files share |
| `IMAGE_TAG` | `verify-ui`'s image | `latest` | the release tag |
| `VERIFIER_TITLE` | `verify-ui` | `AIT Credential Verifier` | the UI's title |
| `INJI_VERIFY_PUBLIC_BASE_URL` | `verify` | `http://verifier.localhost` | the verifier service's URL |
| `INJI_VERIFY_DID_URI` | `verify`, `verify-ui` | `did:web:localhost%3A9095:v1:verify` | the verifier's DID |
| `INJI_VERIFY_DID_PUBLIC_KEY_URI` | `verify` | `did:web:localhost%3A9095:v1:verify#key-0` | the verifier's key id |
| `INJI_VERIFY_REDIRECT_URI` | `verify` | `http://verifier.localhost` | the Verify UI's public URL |
| `TRAEFIK_VERIFY_RULE` | `verify-ui`'s Traefik router | ``Host(`verifier.localhost`)`` | the Verify UI's host |

`INJI_VERIFY_URL` (the Verify UI's public URL) is Demo's, for the Portal's links.

### `verify`

Runs as `root` with `host.docker.internal` and the `*.localhost` names mapped to the host (it fetches the context and status-list URLs). On `verifier-network`, as `verify` and `verify-service`. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `active_profile_env` | | shared | `default` |
| env | `DATABASE_HOST` | | shared | `database` |
| env | `DATABASE_PORT` | | shared | `5432` |
| env | `DATABASE_NAME` | | shared | `inji_verify` |
| env | `DATABASE_SCHEMA` | | shared | `verify` |
| env | `DATABASE_USERNAME` | | shared | `postgres` |
| env | `DATABASE_PASSWORD` | | shared | Secret, committed test-only; must equal the `database` container's `POSTGRES_PASSWORD` |
| env | `INJI_VP_REQUEST_LONG_POLLING_TIMEOUT` | | shared | `55000` |
| env | `INJI_VP_SUBMISSION_BASE_URL` | | environment | `<INJI_VERIFY_PUBLIC_BASE_URL>/v1/verify` |
| env | `INJI_DID_VERIFY_URI` | | environment | From `INJI_VERIFY_DID_URI` |
| env | `INJI_DID_VERIFY_PUBLIC_KEY_URI` | | environment | From `INJI_VERIFY_DID_PUBLIC_KEY_URI` |
| env | `INJI_KEYSTORE_FILE_PASS` | | shared | Secret, committed test-only |
| env | `INJI_VERIFY_REDIRECT_URI` | | environment | The Verify UI's URL |
| env | `INJI_VERIFY_CLAIMS_WITH_META_DATA` | | shared | Stock list |

### `verify-ui`

On `verifier-network`, as `verify-ui` and `verifier`. Traefik routes `TRAEFIK_VERIFY_RULE`'s host to it on port 8000. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `DEFAULT_TITLE` | | environment | From `VERIFIER_TITLE` |
| env | `DEFAULT_THEME` | | shared | `ait_theme` |
| env | `DEFAULT_LANG` | | shared | `en` |
| env | `INTERNET_CONNECTIVITY_CHECK_ENDPOINT` | | shared | `https://dns.google/` |
| env | `INTERNET_CONNECTIVITY_CHECK_TIMEOUT` | | shared | `10000` |
| env | `OVP_QR_HEADER` | | shared | `INJI_OVP://payload=` |
| env | `VERIFIABLE_CLAIMS_CONFIG_URL` | | shared | `/assets/config.json`, the mount below |
| env | `VP_SUBMISSION_SUPPORTED` | | shared | `false` |
| env | `CLIENT_ID` | | shared | `inji-verify-ui` |
| env | `CLIENT_ID_DID` | | environment | From `INJI_VERIFY_DID_URI` |
| env | `DISPLAY_TIMEOUT` | | shared | `120000` |
| env | `VERIFY_SERVICE_API_URL` | | shared | `/v1/verify`, which the UI's nginx proxies to the verifier service |
| mount | `/usr/share/nginx/html/assets/config.json` | `deploy/base/verify-config.json` | shared | Read-only; the claim types the UI offers to request, both installations' |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| Postgres superuser password | `verify` (`DATABASE_PASSWORD`), the Issuer's `database` ([Fixtures to replace](#fixtures-to-replace)) | `postgres` |
| Verify's keystore password | `verify`, `INJI_KEYSTORE_FILE_PASS` | `mosip` |
| The `INJI_VERIFY_*` defaults | The Compose variables above | `verifier.localhost` URLs and a `did:web` on `localhost:9095` |

## Mock Adapter

**Deploy:** `compose.mock.yaml` (`adapter`).

The mock Adapter serves records to Certify's Data-provider plugin and eligibility attributes to the Gateway (`contracts.md` section 2b), read-only, from the installation's CSV. It is in `compose.mock.yaml`, so a stack without that file runs no mock Adapter, and `CERTIFY_RECORD_URL` and `GATEWAY_ELIGIBILITY_URL` name infra's Adapter instead. Infra's Adapter serves no eligibility yet.

**Needs from the other deployments:** nothing. Certify's plugin in the Issuer and the Gateway are its only callers: the Gateway as `http://adapter:8000` on `mock-network`, Certify through Traefik as `adapter.localhost` (`.env.example`'s `CERTIFY_RECORD_URL`). The Adapter holds no token and no Authorization Server setting.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `adapter` | The mock data adapter | built from `mock/adapter/Dockerfile` | yes, until infra's Adapter serves credential data |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | `compose.mock.yaml`'s project and network names | `vc-stack` | the project its files share |
| `INSTALLATION` | the per-installation mount | `ait` | `ait` or `hackathon` |
| `TRAEFIK_ADAPTER_RULE` | `adapter`'s Traefik router | ``Host(`adapter.localhost`)`` | the Adapter's host, if Certify reaches it through Traefik |

### `adapter`

On `mock-network`, reached as `http://adapter:8000`; Traefik routes `TRAEFIK_ADAPTER_RULE`'s host to it on port 8000. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `ADAPTER_CSV` | | shared | `/data/student_identity_data.csv` |
| mount | `/data` | `deploy/<name>/adapter` | installation | Read-only; the CSV is read on every request, so an edit needs no restart |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| The CSV, its whole content | `deploy/<name>/adapter/student_identity_data.csv` | `ait`: generated by `src/tools/generate_csv.py` from `tests/fixtures/students.json` (committed), one row per degree; `hackathon`: the committed roster, edited by hand |

The Mock Adapter itself is the fixture: the real Adapter (`contracts.md` section 2b) replaces it by changing `CERTIFY_RECORD_URL` and `GATEWAY_ELIGIBILITY_URL`.

## Demo

**Deploy:** `compose.mock.yaml` (`keycloak`, `demo-app`), `compose.web-wallet.yaml` (`web-wallet`), `compose.traefik.yaml` (`traefik`; `compose.traefik-tls.yaml` adds HTTPS), `compose.yaml` (`vc-lab`, `renderer`), and `compose.mimoto.yaml` (`mimoto`, `mimoto-db`; local only).

Everything besides the Issuer, Verify, the Gateway and the Adapter: the stand-in Keycloak, the Portal, Inji Web, Traefik, VC Lab and its renderer, and Mimoto with its own Postgres. Traefik is the ingress of every deployment. The Portal runs only with the profile `portal-gateway`. `compose.mimoto.yaml` is never used by CD or any deployment: `scripts/mimoto-up.sh` adds it for its own commands. The Portal needs the Issuer, so it does not run alone.

**Needs from the other deployments:**

- **The Issuer's services**, by name on `certify-network`, which `demo-app` joins: `certify-nginx` (the Portal's issuer-metadata, status-list, revoke and restore calls and its student side's ledger search) and `database` (the Portal's staff pages read Certify's ledger table as `certify_reader`, [The Portal's database role](#the-portals-database-role)). Traefik joins every network (`certify-network`, `trust-network`, `verifier-network`, `wallet-network`, `mock-network` and the default) and reaches every service with a router. Inji Web reaches `vcga` on `trust-network`. Mimoto reaches Certify, Keycloak and the VDR through Traefik, by their `*.localhost` names.
- **The Authorization Server**: `authorization-server.env`, read by `demo-app` ([Authorization Server](#authorization-server)).
- **URLs**: `CERTIFY_PUBLIC_BASE_URL`, read by the issuer-list render, `INJI_VERIFY_URL`, the Verify UI's public URL, and `INJI_WEB_URL`, for the Portal's links.
- **The Gateway token**: not needed.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `keycloak` | Keycloak, the Authorization Server's stand-in (network aliases `keycloak` and `keycloak-server`) | `quay.io/keycloak/keycloak:26.8.1` | yes, until the campus server |
| `demo-app` | The Portal (still named `demo-app` in Compose) | `ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG}`, built from `docker/Dockerfile.ait-vc` | yes |
| `web-wallet` | Inji Web | `injistack/inji-web:0.16.0` | yes |
| `traefik` | Traefik, the ingress | `traefik:v3.7` | yes |
| `vc-lab` | VC Lab | `ghcr.io/mosip-asia/ait-vc:${IMAGE_TAG}`, built from `docker/Dockerfile.ait-vc` | with `compose.yaml` |
| `renderer` | VC Lab's renderer | `ghcr.io/mosip-asia/ait-renderer:${IMAGE_TAG}`, built from `docker/Dockerfile.renderer` | with `compose.yaml` |
| `mimoto-db` | Postgres: Mimoto's database | `postgres:15` | no: local only |
| `mimoto` | ait-mimoto, the Wallet's printer | `ghcr.io/mosip-asia/ait-mimoto:${IMAGE_TAG}`, built from `docker/Dockerfile.mimoto` | no: local only |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | every network and volume name | `vc-stack` | the project its files share |
| `INSTALLATION` | every per-installation mount, env file and volume name; `demo-app` | `ait` | `ait` or `hackathon` |
| `IMAGE_TAG` | `demo-app`, `vc-lab`, `renderer` and `mimoto`'s images | `latest` | the release tag |
| `CERTIFY_PUBLIC_BASE_URL` | `demo-app` | `http://issuer.localhost` | The Issuer's: the ingress's hostname (ask 1) |
| `AUTH_SERVER_ISSUER` | `demo-app`, through `authorization-server.env` | `.env.example`'s, else the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_JWKS_URL` | through `authorization-server.env`; not read by Demo | `.env.example`'s, else the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_TOKEN_ENDPOINT` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_PUBLIC_URL` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_WALLET_CLIENT_ID` | `demo-app`, through `authorization-server.env` | `wallet-demo` | the Issuer's value |
| `KEYCLOAK_DOCKER_AUTH_SERVER` | the stand-in values of `AUTH_SERVER_ISSUER` and `AUTH_SERVER_TOKEN_ENDPOINT` | `http://auth.localhost` | the stand-in's issuer base; its tokens carry `iss=<this>/realms/<realm>` |
| `KEYCLOAK_INTERNAL_BASE_URL` | the stand-in value of `AUTH_SERVER_JWKS_URL` | `http://auth.localhost` | a URL from which the stand-in realm's keys are fetched |
| `KEYCLOAK_PUBLIC_BASE_URL` | the stand-in value of `AUTH_SERVER_PUBLIC_URL` | `http://auth.localhost` | the stand-in Keycloak's browser-facing URL |
| `INJI_WEB_URL` | `demo-app`, `web-wallet` | `http://wallet.localhost` | Inji Web's public URL |
| `INJI_VERIFY_URL` | `demo-app` | `http://verifier.localhost` | the Verify UI's public URL |
| `CERTIFY_DB_PASSWORD` | `demo-app` | `certify_reader_local` | the same value the Issuer's `database` gets ([The Portal's database role](#the-portals-database-role)) |
| `TRUSTED_VCGA_URLS` | `web-wallet` | `http://vcga.localhost,https://vcga.dpi.ait.ac.th` | the VCGAs Inji Web trusts |
| `TRAEFIK_WEB_PORT` | `traefik`'s HTTP host port | `80` | the ingress's HTTP port |
| `TRAEFIK_WEBSECURE_PORT` | `traefik`'s HTTPS host port, in `compose.traefik-tls.yaml` | `443` | the ingress's HTTPS port |
| `TRAEFIK_DASHBOARD_PORT` | `traefik`'s dashboard host port | `8088` | a port kept off any public address |
| `ACME_EMAIL` | `traefik`'s Let's Encrypt account, in `compose.traefik-tls.yaml` | `admin@dpi.ait.ac.th` | the certificate contact |
| `TRAEFIK_AUTH_RULE` | `keycloak`'s Traefik router | ``Host(`auth.localhost`)`` | the stand-in Keycloak's host |
| `TRAEFIK_PORTAL_RULE` | `demo-app`'s Traefik router | ``Host(`portal.localhost`)`` | the Portal's host |
| `TRAEFIK_WALLET_RULE` | `web-wallet`'s Traefik router | ``Host(`wallet.localhost`)`` | Inji Web's host |
| `TRAEFIK_VCLAB_RULE` | `vc-lab`'s Traefik router | ``Host(`lab.localhost`)`` | VC Lab's host |
| `TRAEFIK_DASHBOARD_RULE` | the Traefik dashboard's router | ``Host(`traefik.localhost`)`` | the dashboard's host |

### Authorization Server, as Demo reads it

Demo reads the installation's `authorization-server.env` ([Authorization Server](#authorization-server) lists the five settings and their values) as an `env_file` of `demo-app`. `demo-app` uses the issuer and the public URL for the sign-out link and the phone metadata, the token endpoint for the issuer-list render, and the wallet client for the sign-out link and the render. The stand-in Keycloak serves the realm from `deploy/<name>/mock/keycloak-realm.json`; an installation pointed at another server keeps it running unused.

### `keycloak`

Command, as in Compose: `start-dev --import-realm --health-enabled=true --metrics-enabled=true`. Its hostname is fixed by `KC_HOSTNAME`, `http://auth.localhost`, so the stand-in's issuer is `http://auth.localhost/realms/<realm>`; it trusts `X-Forwarded-*` headers from Traefik. `start-dev` is Keycloak's development mode; Keycloak stands in for the campus Authorization Server, and how it runs in production is infra's. On `mock-network`, as `keycloak` and `keycloak-server`. Traefik routes `TRAEFIK_AUTH_RULE`'s host to it on port 8080. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `KEYCLOAK_ADMIN` | | shared | Secret, committed test-only |
| env | `KEYCLOAK_ADMIN_PASSWORD` | | shared | Secret, committed test-only |
| env | `KC_HOSTNAME` | | shared | `http://auth.localhost` |
| env | `KC_HOSTNAME_STRICT` | | shared | `false` |
| env | `KC_PROXY_HEADERS` | | shared | `xforwarded` |
| env | `KC_HTTP_ENABLED` | | shared | `true` |
| env | `KC_HTTP_PORT` | | shared | `8080` |
| mount | `/opt/keycloak/data/import/realm.json` | `deploy/<name>/mock/keycloak-realm.json` | installation | Read-only; imported on start, so a changed realm needs the container recreated. The committed realm is a fixture ([Fixtures to replace](#fixtures-to-replace-4)) |

### `web-wallet`

Inji Web. On `wallet-network` (as `web-wallet`, `wallet` and `inji-web`) and `trust-network`. Traefik routes `TRAEFIK_WALLET_RULE`'s host to it on port 3004. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `DEFAULT_LANG` | | shared | `en` |
| env | `MIMOTO_URL` | | environment | `<INJI_WEB_URL>/v1/mimoto` |
| env | `TRUSTED_VCGA_URLS` | | environment | The VCGAs it trusts |
| mount | `/etc/nginx/conf.d/default.conf` | `deploy/base/nginx.conf` | shared | Read-only; serves the UI and proxies `/v1/mimoto/` and `/vcga/` to `vcga` |

### `traefik`

Command, as in `compose.traefik.yaml`: `--api.insecure=true --api.dashboard=true --providers.docker=true --providers.docker.exposedbydefault=false --entrypoints.web.address=:80`. It reads the containers' labels through the Docker socket and routes only services with `traefik.enable=true`. `compose.traefik-tls.yaml` replaces the command: it adds the `websecure` entry point on 443 with Let's Encrypt certificates (HTTP challenge) and redirects 80 to it.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/var/run/docker.sock` | `/var/run/docker.sock` | shared | Read-only; the host's Docker socket |
| mount | `/etc/traefik/acme` | `traefik-acme` | environment | `compose.traefik-tls.yaml` only: the named volume `${COMPOSE_PROJECT_NAME}_traefik-acme`, holding the certificates |
| port | `${TRAEFIK_WEB_PORT}:80` | | environment | Public: HTTP, every router |
| port | `${TRAEFIK_DASHBOARD_PORT}:8080` | | environment | Internal: Traefik's API and dashboard |
| port | `${TRAEFIK_WEBSECURE_PORT}:443` | | environment | `compose.traefik-tls.yaml` only. Public: HTTPS, every router |

### `vc-lab`

Runs `python src/vc-lab/main.py`. On the default network and `renderer-network`. Traefik routes `TRAEFIK_VCLAB_RULE`'s host to it on port 4200. No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `RENDERER_URL` | | shared | `http://renderer:8080` |

### `renderer`

VC Lab's own copy of ait-mimoto's print code. It runs whatever template VC Lab sends, so the container is the boundary: only on `renderer-network`, which Compose marks internal and only VC Lab shares, with a read-only filesystem, every capability dropped, `no-new-privileges`, 1 GB of memory and 128 processes at most. No environment, no mounts, no host port.

### `mimoto-db`

Local only (`compose.mimoto.yaml`). No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_USER` | | shared | `postgres` |
| env | `POSTGRES_PASSWORD` | | shared | Secret, committed test-only ([Fixtures to replace](#fixtures-to-replace-4)) |
| mount | `/docker-entrypoint-initdb.d/mimoto_init.sql` | `deploy/base/mimoto_init.sql` | shared | Read-only; Mimoto's database `inji_mimoto`; runs on an empty data directory only |

### `mimoto`

Local only (`compose.mimoto.yaml`): ait-mimoto, Mimoto 0.21 with three changes (`src/mimoto/README.md`). Start it with `scripts/mimoto-up.sh`, which builds it and generates its keystore. It reaches Certify, Keycloak and the VDR through Traefik by their `*.localhost` names, and reads its configuration from the VDR's `/templates/` (`mimoto-bootstrap.properties`). Traefik routes ``Host(`mimoto.localhost`)`` to it on port 8099. No host port. The same file also mounts the installation's `vcga/issuers.json`, `deploy/base/vcga/trusted-verifiers.json` and `deploy/base/mosip-cbeff.xsd` into `vdr`'s templates, and passes `CERTIFY_DID` to `template-sync`.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `container_user` | | shared | `mosip` |
| env | `active_profile_env` | | shared | `default` |
| env | `SPRING_CONFIG_NAME` | | shared | `mimoto` |
| env | `SPRING_CONFIG_LOCATION` | | shared | `/home/mosip/` |
| env | `SPRING_CLOUD_BOOTSTRAP_LOCATION` | | shared | `/home/mosip/mimoto-bootstrap.properties`, the mount below; its config-server URI is `http://vdr.localhost/templates/` |
| env | `oidc_p12_password` | | shared | `local-mimoto`, the local keystore's password |
| env | `WALLET_BINDING_PARTNER_API_KEY` | | shared | Dummy value |
| env | `SPRING_DATASOURCE_URL` | | shared | `jdbc:postgresql://mimoto-db:5432/inji_mimoto` |
| env | `POSTGRES_USER` | | shared | `postgres` |
| env | `POSTGRES_PASSWORD` | | shared | The superuser's password |
| env | `GOOGLE_OAUTH_CLIENT_ID` | | shared | Dummy value |
| env | `GOOGLE_OAUTH_CLIENT_SECRET` | | shared | Dummy value |
| env | `SPRING_CLOUD_LOADBALANCER_ENABLED` | | shared | `false` |
| env | `SPRING_CLOUD_DISCOVERY_ENABLED` | | shared | `false` |
| mount | `/home/mosip/mimoto-default.properties` | `deploy/base/mimoto-default.properties` | shared | Read-only |
| mount | `/home/mosip/mimoto-bootstrap.properties` | `deploy/base/mimoto-bootstrap.properties` | shared | Read-only |
| mount | `/home/mosip/certs` | `deploy/<name>/mimoto` | installation | The client keystore `scripts/mimoto-up.sh` generates (git-ignored); read-write, since Mimoto's key manager writes its own keys into it |

### `demo-app`

The Portal. Its image already contains `src/portal/` and its fixtures; the source mounts are for local development. Its request database (SQLite) is on the named volume `portal-db`, named `${COMPOSE_PROJECT_NAME}_portal-db_${INSTALLATION}` like Certify's database, so a redeploy, or a `down` then `up`, keeps pending requests and approvals. `deploy.sh --wipe` (`--profile '*' down -v`) deletes it when `compose.mock.yaml` is in `COMPOSE_FILE`; without `--profile '*'`, `down -v` keeps the volumes of profiled services such as this one.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `PORTAL_DB` | | shared | `/var/lib/portal/requests.db`: the request database (SQLite), on the `portal-db` volume. No default: the Portal refuses to start without it, naming it |
| env | `INJI_WEB_URL` | | environment | Student deep links (test harness) |
| env | `INJI_VERIFY_URL` | | environment | Links to the Verify UI |
| env | `CERTIFY_PUBLIC_BASE_URL` | | environment | Read only by the issuer-list render |
| env | `INSTALLATION` | | installation | Which directory the render writes into |
| env_file | `deploy/<name>/authorization-server.env` | | installation | The Authorization Server's five settings ([Authorization Server](#authorization-server)), each overridable in `.env` |
| env | `AUTH_SERVER_ISSUER` | | environment | The issuer-list render (phone metadata) |
| env | `AUTH_SERVER_JWKS_URL` | | environment | Not read |
| env | `AUTH_SERVER_TOKEN_ENDPOINT` | | environment | The issuer-list render, and the smoke's token request (`src/tools/issue_and_verify.py` runs in this image) |
| env | `AUTH_SERVER_PUBLIC_URL` | | environment | The sign-out link, and the issuer-list render (phone metadata) |
| env | `AUTH_SERVER_WALLET_CLIENT_ID` | | environment | The sign-out link, and the issuer-list render |
| env_file | `deploy/<name>/portal.env` | | installation | The Portal's own settings, the six below; values in [Per-installation settings](#per-installation-settings). None has a default: the Portal refuses to start without one, naming it |
| env | `PORTAL_TIME_ZONE` | | installation | The IANA time zone every Portal time shows in, labelled with the zone's abbreviation |
| env | `CERTIFY_BASE_URL` | | installation | Certify's API through its nginx on Certify's network (`certify-network`, named `${COMPOSE_PROJECT_NAME}-certify-net`), which the Portal joins: `http://certify-nginx/v1/certify`. The issuer metadata, status lists, the revoke and restore call, and the student side's ledger search |
| env | `CERTIFY_DID_URL` | | installation | Certify's DID document, where the Portal reads the issuer's `did:key` for the student side's ledger search: `http://certify-nginx/.well-known/did.json` |
| env | `CERTIFY_DB_HOST` | | installation | Certify's database, by its name on Certify's network: `database` (port 5432). The staff pages read the ledger table there ([The Portal's database role](#the-portals-database-role)) |
| env | `CERTIFY_DB_NAME` | | installation | `inji_certify` |
| env | `CERTIFY_DB_USER` | | installation | `certify_reader`, the role `scripts/deploy.sh` creates |
| env | `CERTIFY_DB_PASSWORD` | | environment | That role's password, from `.env`, the same value the `database` container gets. Not in `portal.env`. The Portal refuses to start without it, naming it |
| mount | `/var/lib/portal` | `portal-db` | installation | The named volume holding the request database |
| mount | `/app/src/portal` | `src/portal` | shared | Development only |
| mount | `/app/scripts` | `scripts` | shared | Development only |
| mount | `/app/deploy` | `deploy` | shared | Development only |
| mount | `/app/tests/fixtures` | `tests/fixtures` | shared | Development only, read-only |

#### The Portal's database role

The Portal's staff pages, the search on `/registrar` and the "All credentials" page at `/registrar/credentials`, read Certify's `certify.ledger` table directly, as the role `certify_reader`. Everything else the Portal reads from Certify goes through Certify's API at `CERTIFY_BASE_URL`: the issuer metadata, the status lists, the revoke and restore call, and the student side's ledger search.

- **The role and its grants.** `deploy/base/certify_reader.sql` creates `certify_reader` when it is missing, then, on every run, sets `LOGIN` with the password `CERTIFY_DB_PASSWORD` and these grants: `CONNECT` on `inji_certify`, `USAGE` on schema `certify`, and `SELECT` on six columns of `certify.ledger` only (`id`, `credential_id`, `issuance_date`, `credential_type`, `indexed_attributes`, `credential_status_details`), after taking back any other right on that table. It also revokes `TEMP` on `inji_certify` from `PUBLIC`. Two Postgres defaults stay: `PUBLIC`'s `CONNECT` on the server's other databases, and every role's reads of the system catalogs.
- **The deploy step.** `scripts/deploy.sh` runs that file on every run, after it starts the services: it waits for `database` to be healthy (`docker compose up -d --wait database`, which needs Compose 2.1 or newer), then pipes the file into `psql` in that container as `POSTGRES_USER`, and logs `certify_reader is up to date.` A fresh database, an existing one and a changed password all end the same way. A missing or empty `CERTIFY_DB_PASSWORD` stops the deploy at its first step, before any container is touched: `scripts/check-env.sh` lists it as critical and names it. The role isn't created by `docker-entrypoint-initdb.d`, which runs on an empty data directory only.
- **The role check.** `scripts/reader-role-check.sh` connects to `inji_certify` as `certify_reader`, with the password the `database` container got, by the database's name on Certify's network (the image trusts its socket and `127.0.0.1` without a password, so only that path checks it). It prints a `PASS` or `FAIL` line for each of these, then `RESULT PASS` or `RESULT FAIL` and exits 0 or 1: `current_user` is `certify_reader`; `SELECT` of the six columns works; `SELECT` of `certify.credential_config` is refused; `INSERT` into `certify.ledger` is refused; `CREATE TEMP TABLE` is refused; a wrong password is refused. `scripts/reader-role-check.sh psql` runs the same checks with the `psql` on `PATH`, `PGHOST` and `PGPORT` choosing the server and `CERTIFY_DB_PASSWORD` from the environment, as CI does.
- **The Portal's side.** The four `CERTIFY_DB_*` settings above; without one, the Portal refuses to start, naming it. It connects with a 5-second connect timeout and a 10-second statement timeout. When the table can't be read, the staff page says "The credential list can't be read right now" and no more, and the request queue on `/registrar` still shows. The database's error, which names its host and the role, goes to the Portal's log (`docker compose logs demo-app`), as `The ledger table can't be read: ...`.
- **Who can reach it.** The "All credentials" page lists every issued credential with every indexed value the ledger holds (for `ait`, the student's `tokenSub`, `registrationNo` and `fullName` among them) to anyone who picks a registrar persona, which has no password. Thas accepts this only with the Portal kept off any public address until the real sign-in (issuer-v0.1 ticket 17).

#### Reverting to Certify's API

If the Portal loses database access, the staff search goes back to PR 30's search through Certify's API. That search is still in the code, at `GET /registrar/api-search`, behind the same registrar sign-in, linked from no page, and `src/portal/test_search.py` tests it there. The revert is one code change:

1. **Point the staff search back at the API.** In `src/portal/main.py`, `_registrar_page` sets `api_source` on both pages, not only on `/registrar/api-search`, and `_ledger_search` goes. The search then takes a typed field name, matches the exact value in every configuration, with one table per configuration and no paging, and the page says so. `src/portal/test_ledger_search.py` goes, and `test_search.py`'s searches point at `/registrar` again.
2. **Remove the "All" page.** `registrar_credentials` in `src/portal/main.py`, `src/portal/templates/registrar_credentials.html`, the "All credentials" entry in `registrar_nav` in `src/portal/templates/_macros.html`, and `src/portal/test_all_credentials.py`. `_read_ledger` goes with it; `_credentials` and the macros stay: the search uses them.
3. **Remove the database settings and their start-up check.** `LEDGER_DATABASE` in `src/portal/main.py`, the three `CERTIFY_DB_*` lines of both `portal.env` files, `CERTIFY_DB_PASSWORD` in `compose.mock.yaml`'s `demo-app`, the reader-role test in `tests/test_installations.py`, and the settings the Portal's test files set. `src/portal/ledger.py` and `src/portal/ledger_test_db.py` go once nothing imports them.
4. **Drop the deploy step's role.** Step 5b of `scripts/deploy.sh`, `deploy/base/certify_reader.sql`, `scripts/reader-role-check.sh`, `src/portal/test_reader_role.py`, CI's `postgres` service, and `CERTIFY_DB_PASSWORD` in `.env.example`, `scripts/check-env.sh` and `compose.database.yaml`. On each database that has the role, drop it once:

   ```bash
   docker compose exec -T database sh -c \
     'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d inji_certify -c "DROP OWNED BY certify_reader" -c "DROP ROLE certify_reader"'
   ```

   Each CI host-test list (`.github/workflows/ci.yml` and the repo `CLAUDE.md`) loses the test files removed above.

### Fixtures to replace

Every committed value below is test-only; a deployment replaces each one.

| Fixture | Where it is read | Committed value |
|---|---|---|
| The `smoke` client | Each realm, `keycloak-realm.json`: a public client with a direct-access grant, used by `src/tools/issue_and_verify.py` in the checks of `scripts/`. Infra disables or removes it where it decides | Present in both realms |
| Realm users | `keycloak-realm.json`: one per adapter row, sequential usernames. A deployment imports a realm built from its real roster or students, with per-user passwords or federated sign-in, or points the installation at another Authorization Server ([Authorization Server](#authorization-server)); eSignet is such a change | `inji` for every user |
| The `wallet-demo` client | Each realm: allows the redirect URI and web origin `*`; a deployment lists its wallets' own | `*` |
| Keycloak's admin credentials | `keycloak`, `KEYCLOAK_ADMIN` and `KEYCLOAK_ADMIN_PASSWORD` | `admin` / `admin` |
| Postgres superuser password | `mimoto-db` (`POSTGRES_PASSWORD`), `mimoto` (local only) | `postgres` |
| The Portal's client secret | None in this chain: the Portal does not sign in through OpenID Connect (`src/portal/auth.py` is a persona picker). Its session-cookie key, `AIT_DEMO_SESSION_SECRET`, is read by `src/portal/auth.py` and not set by Compose, so the committed default applies; a deployment adds it to the Portal's environment | A default in `src/portal/auth.py` |
| Mimoto's local secrets (not deployed) | `mimoto`: `oidc_p12_password`, `WALLET_BINDING_PARTNER_API_KEY`, `GOOGLE_OAUTH_CLIENT_SECRET` | `local-mimoto`, `unused`, `unused` |
| Development modes | Keycloak's `start-dev`, the Portal's source mounts, Traefik's `--api.insecure=true` dashboard | On |

## Per-installation settings

The values in `deploy/<name>/`, which every deployment above mounts; each directory's `README.md` lists its files.

| Setting | `ait` | `hackathon` |
|---|---|---|
| Stand-in Keycloak realm (`mock/keycloak-realm.json`), the default Authorization Server of `authorization-server.env` ([Authorization Server](#authorization-server)) | `ait` | `hackathon` |
| Scopes | `ait_transcript_vc_ldp`, `ait_student_id_vc_ldp` | `developer_passport_vc_ldp`, `achievement_certificate_vc_ldp` |
| Credential configurations and types (`certify/credentials/`) | `ait-transcript` (`AitTranscriptCredential`), `ait-student-id` (`StudentIdCredential`, `AitIdCredential`) | `developer-passport` (`DeveloperPassportCredential`), `achievement-certificate` (`AchievementCertificateCredential`) |
| JSON-LD contexts (`vdr/contexts/`) | `transcript/v1.json`, `student-id/v1.json` | `developer-passport/v1.json`, `achievement/v1.json` |
| Adapter CSV (`adapter/student_identity_data.csv`) | Generated by `src/tools/generate_csv.py` from `tests/fixtures/students.json` (committed), one row per degree | The committed roster, edited by hand, one row per participant |
| Enabled Gateway types (`GATEWAY_ENABLED_SCOPES`) | `ait_transcript_vc_ldp` | `developer_passport_vc_ldp achievement_certificate_vc_ldp` |
| Gateway checks | `no_holds`, `conferred`, `zero_balance` | Developer Passport `on_roster`; Achievement `on_roster`, `winner` |
| Gateway token (`GATEWAY_AUTH_TOKEN`, equal to the plugin's `mosip.certify.gateway.auth-token`), committed test-only value | `dev-only-ait-gateway-token` | `dev-only-hackathon-gateway-token` |
| Issuer display | "AIT University Registrar" | "AIT Hackathon" |
| Wallet client; test-only client | `wallet-demo`; `smoke` | `wallet-demo`; `smoke` |
| Issuer list (`vcga/issuers.json`) | issuer id `AITUniversity`; also `public-gateway-mobile.conf.template` | issuer id `AITHackathon` |
| Test fixtures | `smoke.json` | `smoke.json` |
| The Portal's time zone (`portal.env`, `PORTAL_TIME_ZONE`) | `Asia/Bangkok` | `Asia/Bangkok` |
| The Portal's Certify URLs (`portal.env`, `CERTIFY_BASE_URL`, `CERTIFY_DID_URL`) | `http://certify-nginx/v1/certify`, `http://certify-nginx/.well-known/did.json` | the same |
| The Portal's database settings (`portal.env`, `CERTIFY_DB_HOST`, `CERTIFY_DB_NAME`, `CERTIFY_DB_USER`; the password is `CERTIFY_DB_PASSWORD` in `.env`) | `database`, `inji_certify`, `certify_reader` | the same |

## URLs in credentials or fetched by verifiers

Each needs a stable public hostname from the first real issuance (ask 1). Dev and UAT credentials are throwaway because these URLs encode the environment.

| URL | Set by | Local value | Why it must be stable |
|---|---|---|---|
| JSON-LD context, one per credential type | The `context` and the template's `@context` in `deploy/<name>/certify/credentials/*.json`, rewritten by `template-sync` to `VDR_BASE_URL` | `http://vdr.localhost/contexts/<type>/v1.json`, through Traefik to `vdr` | Embedded in every credential; fetched by every verifier |
| Status-list URL | Certify, from `mosip_certify_domain_url` (`CERTIFY_PUBLIC_BASE_URL`) | `http://issuer.localhost/v1/certify/credentials/status-list/<id>` | Embedded in every credential (`credentialStatus.statusListCredential`); fetched by every verifier for revocation |
| Issuer identifier | `CERTIFY_DID` in `.env` (the properties' `did-url`), written by `scripts/deploy.sh` from the keystore, and every `credential_config` row's `did_url`, written by `template-sync` | `did:key:…` | Embedded; a `did:key` needs no host |
| Credential issuer (OpenID4VCI) | `mosip.certify.identifier`, Certify's domain URL | `http://issuer.localhost` | Wallets fetch its metadata. It is not the access tokens' audience: Certify accepts a token whose `aud` holds one of `mosip.certify.authn.allowed-audiences` in the installation's properties, the credential endpoint `…/v1/certify/issuance/credential` in the network (`http://certify-nginx`, with and without `:80`) or on `CERTIFY_PUBLIC_BASE_URL` |
| The Authorization Server's issuer | `AUTH_SERVER_ISSUER` ([Authorization Server](#authorization-server)) | `.env.example`'s `https://oauth-dev.ait-itserv.dpi.ait.ac.th/realms/ait-dev`; the stand-in's `http://auth.localhost/realms/<realm>` | In every access token and Certify's metadata; Certify's issuer URI must equal it |

In a deployment every context URL is `<VDR_BASE_URL>/contexts/<type>/v1.json`. The credential files carry the local `http://vdr.localhost/...` addresses, and `template-sync` rewrites them to `VDR_BASE_URL` at every start, for every file of the installation. So the VDR's hostname is the host of the contexts, and Certify's public base URL is the host of the credential issuer and the status lists. What those hosts must block is in [Ingress the Issuer needs](#ingress-the-issuer-needs) and the [Ingress allowlist](#ingress-allowlist).

Each row carries its context URL twice, and both must name it identically: the `context` column (plain text) and the `@context` array inside the `vc_template` column, which is base64-encoded JSON. `template-sync` writes both from the same credential file, after the rewrite.

Every credential's `id` also starts with `mosip.certify.data-provider-plugin.id-field-prefix-uri`, `https://ait.example/credential/` in both installations: embedded, never fetched.

## Ingress allowlist

Only Traefik publishes host ports. It routes by host: each service with `traefik.enable=true` has a router whose rule is a `TRAEFIK_*_RULE` variable, and every path of that host reaches the service. Services without a router (`database`, `certify`, `template-sync`, `verify`, `renderer`, `mimoto-db`) are internal. Certify's management, ledger-search, status and credential-configuration APIs are unauthenticated in stock Certify, so this list is part of what infra deploys.

| Host port | Deployment | Service | Exposure | Public paths |
|---|---|---|---|---|
| `${TRAEFIK_WEB_PORT}` (`80`) | Demo | `traefik` | public | Every router below; with `compose.traefik-tls.yaml`, a redirect to HTTPS |
| `${TRAEFIK_WEBSECURE_PORT}` (`443`) | Demo | `traefik` | public | `compose.traefik-tls.yaml` only: every router below, over HTTPS |
| `${TRAEFIK_DASHBOARD_PORT}` (`8088`) | Demo | `traefik` | internal | None: Traefik's API and dashboard (`--api.insecure=true`) |

| Router rule (local default) | Deployment | Service and port | Public paths |
|---|---|---|---|
| `TRAEFIK_CERTIFY_RULE` (`issuer.localhost`) | Issuer | `nginx`, 80 | Certify's public base URL (ask 1). Public: `/.well-known/openid-credential-issuer`, `/.well-known/did.json`, `/v1/certify/.well-known/`, `/v1/certify/issuance/`, and `GET /v1/certify/credentials/status-list/` (verifiers fetch it). Every other path is blocked: the nginx forwards every `/v1/certify/` path, so the ingress blocks `/v1/certify/ledger-search`, the status API `POST /v1/certify/credentials/status` (revoke), the credential-configuration API and the actuator |
| `TRAEFIK_VDR_RULE` (`vdr.localhost`) | Issuer | `vdr`, 80 | `/contexts/` (verifiers fetch it), `/templates/`, `/assets/`, `/base-assets/` |
| `TRAEFIK_VCGA_RULE` (`vcga.localhost`) | Issuer | `vcga`, 80 | The issuer list, the trusted verifiers and the trusted VCGAs |
| `TRAEFIK_VERIFY_RULE` (`verifier.localhost`) | Verify | `verify-ui`, 8000 | The Verify UI; its `/v1/verify` goes to the verifier service (VP submission from phones is off) |
| `TRAEFIK_GATEWAY_RULE` (`gateway.localhost`) | Gateway | `gateway`, 8000 | None: the Gateway is internal. Locally Certify reaches it through this router |
| `TRAEFIK_ADAPTER_RULE` (`adapter.localhost`) | Mock Adapter | `adapter`, 8000 | None: the Adapter is internal. Locally Certify reaches it through this router |
| `TRAEFIK_AUTH_RULE` (`auth.localhost`) | Demo | `keycloak`, 8080 | The Authorization Server: `/realms/<realm>/` and `/resources/`. Internal: `/admin/` |
| `TRAEFIK_PORTAL_RULE` (`portal.localhost`) | Demo | `demo-app`, 4100 | The Portal |
| `TRAEFIK_WALLET_RULE` (`wallet.localhost`) | Demo | `web-wallet`, 3004 | Inji Web |
| `TRAEFIK_VCLAB_RULE` (`lab.localhost`) | Demo | `vc-lab`, 4200 | VC Lab |
| `TRAEFIK_DASHBOARD_RULE` (`traefik.localhost`) | Demo | Traefik's dashboard | None |
| ``Host(`mimoto.localhost`)``, fixed | Demo | `mimoto`, 8099 | None: local only |

## Start order and readiness

1. Postgres first: `database` (Certify's and Verify's), and locally `mimoto-db`. Their init scripts run on an empty data directory only. `certify`, `template-sync` and `verify` wait for `database` to be healthy.
2. `template-sync` runs and exits before Certify starts (`service_completed_successfully`).
3. Keycloak before Certify validates tokens: Certify fetches the server's keys from `AUTH_SERVER_JWKS_URL`. On issuer-dev, infra's Keycloak is already up.
4. Certify, then its nginx; the adapter and the Gateway in any order (neither the Gateway nor the plugin calls anything at startup); `vdr`, `vcga`, `web-wallet` and Traefik in any order. `vc-lab` starts after `renderer` starts, without waiting for it. Mimoto starts once `mimoto-db` is healthy and `vdr` has started.
5. Certify's nginx and Inji Web's nginx name their upstreams through variables with `resolver 127.0.0.11 valid=10s`, so they re-resolve per request (cached ten seconds) and follow a recreated upstream without a restart. `127.0.0.11` is Docker's embedded DNS and exists only under Docker; elsewhere that line names the platform's resolver. Traefik follows containers through the Docker socket. `verify-ui`'s stock proxy to the verifier service does not re-resolve, so a deployment restarts `verify-ui` after recreating `verify`.
6. Before `docker compose up`, `scripts/deploy.sh` generates the keystore when it is missing and writes its `did:key` to `CERTIFY_DID` in `.env`, at every run. With a key held by infra (ask 2), `CERTIFY_DID` is set once.
7. A row changed through template-sync needs nothing restarted. Where Mimoto's metadata cache isn't 0, Mimoto hands out the old metadata until the cache expires. A changed credential file needs `template-sync` run again, which every `scripts/deploy.sh` run does; a changed jar, a new Certify image and Certify recreated; a changed realm, `keycloak` recreated; a changed `gateway.env`, the Gateway recreated; a changed Authorization Server setting, Certify and `demo-app` recreated; a changed adapter CSV, nothing.

## How this page is checked

`tests/test_configuration_contract.py` (host only, no Docker; CI's host-tests job runs it) compares this page with the root `compose*.yaml` files, all but `compose.certify-build.yaml`, in both directions: each check fails on an entry present on one side only, or in the wrong deployment's section.

- Deployments: a section is a deployment when it has a `**Deploy:**` line, which names each Compose file with its services in brackets, `` `compose.mock.yaml` (`gateway`) ``. Each file exists and defines the services named with it, every Compose service is named by exactly one Deploy line, and each deployment has a `**Needs from the other deployments:**` line.
- Services: a section's Services table names the services of its Deploy line, and each Image cell equals the service's `image`, `built from <Dockerfile path>`, or both, comma-separated.
- Per service: the rows under a service's heading (Kind, Name, Scope, and Source for a mount) equal what every Compose file that defines the service gives it, overlays such as `compose.mimoto.yaml` and `compose.traefik-tls.yaml` included: the name of every `environment` entry; every `env_file` path, and the variable names in it, read from every installation's copy (each must name the same variables in every installation); every volume's container target, with its source as a repository path (`<name>` for the installation) or a named volume's key; and every `ports` entry as written. Scope is derived from the Compose value or source: `installation` when it contains `${INSTALLATION}`, `environment` for any other `${…}`, else `shared`; a named volume takes the scope of its top-level `name:`. A variable an env file sets is `environment` when its value there is a `${…}` that `.env` can override, else `installation`.
- Compose variables: a section's Variable column equals the `${…}` names its services' specs and env files interpolate, the environment entries passed through without a value, and the top level (project name, networks, volumes) of the files that define those services.
- Compose files: every `compose….yaml` the page names exists.
- [Ingress allowlist](#ingress-allowlist): the host ports equal Compose's published host ports, each with its service and a deployment whose Deploy line names it, and each Exposure is `public` or `internal`.

It does not check values (environment values, Compose defaults, "A deployment sets", the Notes column), command flags, mount options, networks, profiles, the allowlist's router table or paths, whether a port's exposure is right, any URL (the URL tables, the context URLs, the nginx routes, [Ingress the Issuer needs](#ingress-the-issuer-needs)), the Servers section, the Fixtures to replace tables, the [Per-installation settings](#per-installation-settings), or the start order and scaling text.
