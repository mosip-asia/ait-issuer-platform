# Issuer platform v0.1 — configuration contract to infra

Status: draft of 2026-10-21, regrouped by deployment 2026-10-30, for the handover due 2026-11-20. Terms follow [`CONTEXT.md`](../../../CONTEXT.md). This is the deployment configuration of [`contracts.md`](contracts.md) section 6. It describes both installations; their values are the directories [`deploy/ait/`](../../../deploy/ait/README.md) and [`deploy/hackathon/`](../../../deploy/hackathon/README.md), and everything else it names lives in `vc-stack/`. Any later change to this page or to either directory goes to the infra team before it is applied.

Not yet handed to the infra team (record the date here when it happens, YYYY-MM-DD), with both `installations/<name>/` directories.

The `Deploy` workflow (`.github/workflows/deploy.yml`) ships the demo to the team's own GCE VM with `run-demo.sh`; it is not the infra deployment and this page does not describe it.

How to read it: `vc-stack/` has one folder per deployment, each with its own `compose.yaml`, and `vc-stack/compose.yaml` includes all five. A deployment's section says which folder to deploy, what it needs from the other deployments, the Compose variables it reads, its services (images, environment, mounted files, host ports), and the fixtures a deployment replaces. Sections after the five are about all of them: the installations' values, the URLs credentials carry, the ingress allowlist and the start order.

| Deployment | Folder | Holds |
|---|---|---|
| [Issuer](#issuer) | `vc-stack/issuer/` | Postgres, Certify, certify-nginx, the mock VDR |
| [Gateway](#gateway) | `vc-stack/gateway/` | the Gateway (the optional Approval gate Certify's Data-provider plugin asks) |
| [Verify](#verify) | `vc-stack/verify/` | Verify's Postgres, the verifier service, the Verify UI |
| [Mock Adapter](#mock-adapter) | `vc-stack/mock-adapter/` | the mock Adapter |
| [Demo](#demo) | `vc-stack/demo/` | everything else: Keycloak, the Portal, Mimoto, Inji Web, the public gateway |

## The two asks

Both travel with this page. Each is a request to the infra team, made with the handover by 2026-11-20 and needed in place for both installations by 2026-12-18, the hackathon chain deadline.

1. **Stable public hostnames.** Thas asks for stable public hostnames for every URL in [URLs in credentials or fetched by verifiers](#urls-in-credentials-or-fetched-by-verifiers), per installation, from the first real issuance: Certify's public base URL, which is the hostname of the ingress in front of the Issuer (it becomes the credential issuer and the host of every status-list URL and of the JSON-LD contexts, which the ingress takes from the `vdr` container), and the Authorization Server's issuer. A credential carries these URLs for life, so Dev and UAT credentials are throwaway because their URLs encode the environment.
2. **Signing-key custody.** Thas asks the infra team to hold the signing key of each Certify instance. Certify supports a PKCS12 keystore (today's local form: Certify creates `local.p12` in its keystore mount on first start) or PKCS#11 (an HSM); the keystore type, path and password are `mosip.kernel.keymanager.hsm.*` in `vc-stack/config/certify-default.properties`.

## Servers

Two servers run the stack, each a Compose file that includes some of the five folders. Both run in the Compose project `vc-stack`, so a file run alone shares the full stack's volumes, keystore and DID; a folder or file run alone passes `--env-file vc-stack/.env`.

| Server | Compose file | Deployments | What it is |
|---|---|---|---|
| transcript-demo | `vc-stack/compose.yaml` | Issuer, Gateway, Verify, Mock Adapter, Demo | The demo server: the whole stack, with the stand-in Keycloak, for showing the journey end to end. Host `*.transcript-demo.ait-vc.dpi.ait.ac.th` (the infra team's), which was the Dev environment before the split |
| issuer-dev | `vc-stack/issuer-dev.yaml` | Issuer, Gateway, Mock Adapter | The dev server, for integrating real components with the Issuer. It runs against infra's Keycloak (`AUTH_SERVER_*` set to it, [Authorization Server](#authorization-server)), and drops the Mock Adapter once infra's Adapter serves both the record and the eligibility: the include of `mock-adapter/` leaves `issuer-dev.yaml`, and `CERTIFY_RECORD_URL` and `GATEWAY_ELIGIBILITY_URL` in `vc-stack/.env` name infra's Adapter |

Each stack has a no-Gateway form: the same Compose file with `gateway/` left out, merging `vc-stack/issuer/no-gateway.yaml` over the Issuer's file, which sets Certify's plugin switch off in its environment. The Issuer then asks no Gateway and issues every record the Adapter serves to whoever may sign in at the Authorization Server. Every script runs the form `COMPOSE_FILE` names (relative to `vc-stack/`), for example `COMPOSE_FILE=compose-no-gateway.yaml ./run-demo.sh`, so a run without the Gateway edits no committed file.

| No-Gateway form | Stack | Certify's environment |
|---|---|---|
| `vc-stack/compose-no-gateway.yaml` | `vc-stack/compose.yaml` | `MOSIP_CERTIFY_GATEWAY_ENABLED=false`, `MOSIP_CERTIFY_GATEWAY_URL=NO GATEWAY` |
| `vc-stack/issuer-dev-no-gateway.yaml` | `vc-stack/issuer-dev.yaml` | `MOSIP_CERTIFY_GATEWAY_ENABLED=false`, `MOSIP_CERTIFY_GATEWAY_URL=NO GATEWAY` |

issuer-dev runs `docker compose --env-file vc-stack/.env -f vc-stack/issuer-dev.yaml up -d --build`, then `./vc-stack/bootstrap.sh --did-refresh`, after every `compose up`. It writes Certify's live `did:key` (a fresh keystore's new key) to every `credential_config` row and to `CERTIFY_DID` in `vc-stack/.env`, which a credential's issuer reads, and moves the AIT row's context URL to `<CERTIFY_PUBLIC_BASE_URL>/contexts/transcript/v1.json` (an `https` base, the ingress's hostname); it recreates Certify only when something changed. Without it Certify signs as the seed's placeholder DID, and no verifier accepts the credential. The plain `compose up` leaves the seed's `http://host.docker.internal:9098`, which is Demo's `public-gateway` and does not exist on issuer-dev. The refresh covers only the AIT row: the hackathon rows keep the seed's URLs ([URLs](#urls-in-credentials-or-fetched-by-verifiers) has the workaround). `./vc-stack/issuer-smoke.sh` checks it (Certify with the Data-provider plugin and the gate as configured, the DID it signs as, the issuer metadata, the contexts, and with the gate on every persona through the Gateway and `gateway_error` with the Adapter down). It has no Authorization Server of its own, so it issues no credential; the full-stack `smoke.sh` does.

issuer-dev's ingress is infra's. It routes the OpenID4VCI paths, `/.well-known/` and `/contexts/` to `certify-nginx`, the Issuer's single entry point, which proxies `/contexts/` to `vdr`, and its hostname is the public base URL, `CERTIFY_PUBLIC_BASE_URL` in `vc-stack/.env`. [Issuer → Ingress the Issuer needs](#ingress-the-issuer-needs) lists the paths. On transcript-demo the same routes are `public-gateway`'s, in Demo.

issuer-dev's hostname is not recorded here yet.

## Issuer

**Deploy:** `vc-stack/issuer/` (`vc-stack/issuer/compose.yaml`; `vc-stack/issuer-dev.yaml` runs it beside the Gateway and the Mock Adapter).

The Issuer is the deployment of Certify and what it needs to sign: Postgres, Certify with the Data-provider plugin, certify-nginx, and the mock VDR that serves the Issuer's JSON-LD contexts until the real VDR does. Every service it depends on is in the folder, so it runs alone. With the gate on, as each installation's properties set it, Certify's plugin calls the Gateway ([Gateway](#gateway)) on every credential request, so a request is refused with `gateway_error` unless the Gateway folder runs beside this one. With the gate off (`mosip.certify.gateway.enabled=false` and `mosip.certify.gateway.url=NO GATEWAY`, set through Certify's environment as the [no-Gateway forms](#servers) do), it calls no Gateway.

**Needs from the other deployments:**

- **The Authorization Server**: the five `AUTH_SERVER_*` settings ([Authorization Server](#authorization-server)). The stand-in is Keycloak in Demo; issuer-dev uses infra's Keycloak.
- **The Adapter**: `CERTIFY_RECORD_URL`, the whole URL of the student's record with `{sub}` where the plugin puts the token's `sub` (for the SIS Adapter, `.../student/{sub}/transcript`); unset, the Mock Adapter's, `http://adapter:8000/student/{sub}/transcript` for both installations ([Mock Adapter](#mock-adapter)). A URL that is not `http(s)` or holds no `{sub}` stops Certify at startup; with no Adapter answer, the Issuer fails with `adapter_error`.
- **The Gateway** ([Gateway](#gateway)), with the gate on only, by name on the shared Docker network: `http://gateway:8000`, the URL in the installation's Certify properties. The plugin asks its `POST /evaluations` before it fetches a record; with no Gateway answer, the Issuer fails closed with `gateway_error`.
- **The Gateway token**, with the gate on only: the plugin's `mosip.certify.gateway.auth-token` (in the Issuer) equals the Gateway's `GATEWAY_AUTH_TOKEN`, and no other deployment holds it.
- **URLs**: `CERTIFY_PUBLIC_BASE_URL`, the hostname of the ingress in front of the Issuer, which also serves `/contexts/` (through `certify-nginx` to `vdr`). Nothing from Verify.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `database` | Postgres: Certify's database | `postgres:15` | yes |
| `certify` | Inji Certify, with the Data-provider plugin | `injistack/inji-certify-with-plugins:0.14.0` | yes |
| `certify-nginx` | Certify's nginx | `nginx:stable` | yes |
| `vdr` | The static mock VDR (JSON-LD contexts) | `nginx:stable` | yes |

Stock images are pinned by tag as committed; `nginx:stable` and `postgres:15` are moving tags, which infra may pin by digest.

Where the images come from: CI publishes no image. The `Plugin` workflow publishes only the plugin jar, as a workflow artifact ([Plugin jar](#plugin-jar)); the `Test` workflow never publishes. The images Thas builds (the Gateway, the Mock Adapter and the Portal) are built by `run-demo.sh` (`docker compose build`, every image of the stack form: `demo-app`, `adapter` and, unless a no-Gateway form runs, `gateway`) from the Dockerfiles of the commit being run, with the repository root as build context. No registry exists yet (owner's decision), so infra builds them from the tagged commit the same way. The spec named two built images (Gateway, Portal) and a CI publication; the Mock Adapter is a third, and nothing is published.

### Compose variables

Compose substitutes these from `vc-stack/.env` (written by `bootstrap.sh` with the local defaults, copied from the VM's `app.env` by the `Deploy` workflow), in the Compose file and in the installation's `authorization-server.env`. The `KEYCLOAK_*` ones only build the stand-in values of the `AUTH_SERVER_*` settings; an environment that sets those five needs none of them.

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `INSTALLATION` | every per-installation mount and env file | none, required | `ait` or `hackathon` |
| `CERTIFY_PUBLIC_BASE_URL` | `certify` (domain URL, allowed audience) | `http://certify-nginx` | Certify's public base URL: the ingress's hostname (ask 1, [URLs](#urls-in-credentials-or-fetched-by-verifiers)) |
| `CERTIFY_DB_PASSWORD` | `database`, where `scripts/deploy.sh` sets it on the Portal's role `certify_reader` ([The Portal's database role](#the-portals-database-role)) | `certify_reader_local` (`.env.example`) | a password of its own; required: `scripts/check-env.sh` fails the deploy without it |
| `CERTIFY_DID` | `certify` (the properties' `did-url`: a credential's issuer, `did.json`'s id) | the seed's placeholder `did:key`, until `bootstrap.sh --did-refresh` writes the live one | nothing: `--did-refresh` writes it after every `compose up` |
| `CERTIFY_RECORD_URL` | `certify` (the properties' `mosip.certify.adapter.record-url`, the record URL with `{sub}`), passed only when set | unset: the properties fall back to the Mock Adapter's, `http://adapter:8000/student/{sub}/transcript` (both installations) | the SIS Adapter's `.../student/{sub}/transcript` (issuer-dev sets it in `app.env`) |
| `MOSIP_CERTIFY_GATEWAY_ENABLED` | `certify` (the plugin's switch, `mosip.certify.gateway.enabled`, over the properties' value), passed only when set | unset: the properties' `true`, the gate on | `false` for a run without the Gateway, with `MOSIP_CERTIFY_GATEWAY_URL=NO GATEWAY`; the no-Gateway forms set both whatever `.env` says |
| `MOSIP_CERTIFY_GATEWAY_URL` | `certify` (`mosip.certify.gateway.url`, over the properties' value), passed only when set | unset: the properties' `http://gateway:8000` | `NO GATEWAY` with the gate off, or another Gateway's `http(s)` URL with it on |
| `AUTH_SERVER_ISSUER` | `certify`, through `authorization-server.env` | the stand-in realm's ([Authorization Server](#authorization-server)) | the environment's Authorization Server, when it is not the stand-in (ask 1) |
| `AUTH_SERVER_JWKS_URL` | `certify`, through `authorization-server.env` | the stand-in realm's | the environment's Authorization Server, when it is not the stand-in |
| `AUTH_SERVER_TOKEN_ENDPOINT` | through `authorization-server.env`; not read by Certify | the stand-in realm's | the environment's Authorization Server, when it is not the stand-in |
| `AUTH_SERVER_PUBLIC_URL` | through `authorization-server.env`; not read by Certify | the stand-in realm's | the environment's Authorization Server, when it is not the stand-in |
| `AUTH_SERVER_WALLET_CLIENT_ID` | `certify` (the first allowed audience), through `authorization-server.env` | the stand-in realm's | the environment's Authorization Server, when it is not the stand-in |
| `KEYCLOAK_DOCKER_AUTH_SERVER` | the stand-in values of `AUTH_SERVER_ISSUER` and `AUTH_SERVER_TOKEN_ENDPOINT` | `http://keycloak:8080` | the stand-in's issuer base; its tokens carry `iss=<this>/realms/<realm>` |
| `KEYCLOAK_INTERNAL_BASE_URL` | the stand-in value of `AUTH_SERVER_JWKS_URL` | `http://host.docker.internal:9080` | a URL from which Certify fetches the stand-in realm's keys |
| `KEYCLOAK_PUBLIC_BASE_URL` | the stand-in value of `AUTH_SERVER_PUBLIC_URL` | `http://localhost:9080` | the stand-in Keycloak's browser-facing URL |

`bootstrap.sh` also reads `vc-stack/.env` for values Compose does not use: `PUBLIC_BASE_URL`, `STUDENT_CONTEXT_URL` (the AIT context URL, below) and the harness's `MIMOTO_PUBLIC_BASE_URL` and `OIDC_P12_PASSWORD`.

### Authorization Server

What an installation trusts is five settings in `installations/<name>/authorization-server.env`, the only configuration files that name a realm path. Compose reads that file as an `env_file` of `certify` and `demo-app`; `bootstrap.sh` and `smoke.sh` read it back through `docker compose config`, so every reader sees the same values. Each line is `KEY=${KEY:-<stand-in value>}`: an environment that sets the variable in `vc-stack/.env` (on the VM, `app.env`) wins, and one that does not runs against the installation's stand-in Keycloak realm. Pointing an installation at another server, infra's Keycloak on issuer-dev or the campus realm, is setting the five variables there; no file changes. The stand-in values follow the `KEYCLOAK_*` Compose variables above.

| Setting | Read by | `ait`, local and CI | `hackathon`, local and CI | Another environment |
|---|---|---|---|---|
| `AUTH_SERVER_ISSUER` | Certify (`mosip.certify.authorization.url`, `mosip.certify.authn.issuer-uri`, so its metadata's `authorization_servers`); the phone metadata's rewrite | `http://keycloak:8080/realms/inji` | `http://keycloak:8080/realms/hackathon` | The server's issuer, exactly as its tokens carry `iss`, reachable from Mimoto in the network |
| `AUTH_SERVER_JWKS_URL` | Certify (`mosip.certify.authn.jwk-set-uri`) | `http://host.docker.internal:9080/realms/inji/protocol/openid-connect/certs` | `http://host.docker.internal:9080/realms/hackathon/protocol/openid-connect/certs` | The server's JWKS URL, reachable from Certify |
| `AUTH_SERVER_TOKEN_ENDPOINT` | Mimoto's issuer list (`authorization_audience`, `proxy_token_endpoint`), rendered by `src/tools/render_mimoto_issuers_config.py` and patched by `bootstrap.sh`; the smoke's token request | `http://keycloak:8080/realms/inji/protocol/openid-connect/token` | `http://keycloak:8080/realms/hackathon/protocol/openid-connect/token` | The server's token endpoint, reachable in the network |
| `AUTH_SERVER_PUBLIC_URL` | The Portal's sign-out link; `bootstrap.sh` and `smoke.sh` (Mimoto's `authorization_endpoint` must start with it); the phone metadata | `http://localhost:9080/realms/inji` | `http://localhost:9080/realms/hackathon` | The issuer as a browser reaches it; for a server with one public name, the issuer itself |
| `AUTH_SERVER_WALLET_CLIENT_ID` | Mimoto's issuer list (`client_id`); Certify's first allowed audience; the Portal's sign-out link | `wallet-demo` | `wallet-demo` | The client the server registers for Mimoto (test harness) |

The Issuer reads only the issuer, the JWKS URL and the wallet client; the other two are Demo's ([Demo](#demo)). transcript-demo runs the stand-in today: `app.env` sets no `AUTH_SERVER_*` variable, so its values are the stand-in's with the VM's `KEYCLOAK_PUBLIC_BASE_URL`. `smoke.sh` runs only against the stand-in, because its direct-access grant on the `smoke` client needs the realm's test users; it fails unless the stand-in realm is the configured issuer. The Keycloak containers in Demo keep running whichever server is configured.

### Plugin jar

- **One generic artifact**, `issuer-data-provider-plugin.jar`, built from `plugin/` against `io.inji.certify:certify-integration-api:0.14.0` (Java 21, every dependency `provided`, so the jar carries one class). The same jar serves every installation; ten keys in the installation's Certify properties configure it: the plugin selection and scan package, `mosip.certify.adapter.record-url` (from `CERTIFY_RECORD_URL`, an `http(s)` URL holding `{sub}`) and its two timeouts, the switch `mosip.certify.gateway.enabled`, and the Gateway's URL, token and two timeouts. The switch is required, `true` or `false`: with `true` the URL is an `http(s)` URL and the token is required; with `false` the URL is the literal `NO GATEWAY` and the token and timeouts are not read. A missing, non-boolean or contradictory setting stops Certify at startup. Certify's log names the setting: `IssuerDataProviderPlugin selected: gateway.enabled=<true|false>, Gateway <URL or NO GATEWAY>, Adapter <URL>`.
- **How infra receives it** (proposed default): the `Plugin` workflow's artifact of the tagged commit. The workflow runs on every push to a branch other than `main`, on pull requests and by hand; for a tag, run it by hand on the tag (Actions → Plugin → Run workflow). The artifact is named `issuer-data-provider-plugin-<commit sha>` and holds the jar; it expires with the repository's artifact retention, so infra keeps its own copy. The same jar can be built from the commit: `docker run --rm -v "$PWD/plugin:/src" -w /src maven:3.9-eclipse-temurin-21 mvn -q package` writes `plugin/target/issuer-data-provider-plugin.jar`.
- **Mount**: a single file, read-only, at `/home/inji/additional_jars/issuer-data-provider-plugin.jar`, never the directory, which would hide the four jars bundled in the image. Compose refuses to start Certify when the file is missing. A changed jar needs Certify recreated and its nginx restarted. (The spec wrote `/home/mosip/additional_jars/`; the image's path is `/home/inji/`.)

### Ingress the Issuer needs

The Issuer has no public service of its own. An ingress in front of it, `public-gateway` on transcript-demo and infra's on issuer-dev, carries the paths below, and its hostname is `CERTIFY_PUBLIC_BASE_URL`. Everything else stays internal: in stock Certify the management, ledger-search, status and credential-configuration APIs are unauthenticated, and `certify-nginx` forwards every `/v1/certify/` path to Certify, so the ingress, not the nginx, does the blocking.

| Path | Routes to | Why it is public |
|---|---|---|
| `/.well-known/openid-credential-issuer`, `/.well-known/did.json` | `certify-nginx` (port 80) | Wallets fetch the issuer metadata; the issuer's `did:web` resolves here |
| `/v1/certify/.well-known/`, `/v1/certify/issuance/` | `certify-nginx` | The OpenID4VCI endpoints wallets call |
| `GET /v1/certify/credentials/status-list/` | `certify-nginx` | Verifiers fetch the status list |
| `/contexts/` | `certify-nginx`, which proxies to `vdr` | Verifiers fetch the JSON-LD contexts |

`vdr` publishes no host port; `certify-nginx` reaches it as `vdr:80` in the Docker network, so an ingress needs only `certify-nginx`. transcript-demo's `public-gateway` routes `/contexts/` to `vdr` itself.

### `database`

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_USER` | | shared | `postgres`, the superuser every service of the Issuer uses today |
| env | `POSTGRES_PASSWORD` | | shared | Secret, committed test-only ([Fixtures to replace](#fixtures-to-replace)) |
| env | `CERTIFY_DB_PASSWORD` | | environment | The password of the Portal's read-only role `certify_reader`, which `scripts/deploy.sh` sets from this container at every run ([The Portal's database role](#the-portals-database-role)) |
| mount | `/docker-entrypoint-initdb.d/certify_init.sql` | `vc-stack/certify_init.sql` | shared | Certify's schema; runs on an empty data directory only |
| mount | `/docker-entrypoint-initdb.d/certify_seed.sql` | `deploy/<name>/certify_seed.sql` | installation | The `credential_config` rows (templates, contexts, scopes); runs after `certify_init.sql`, on an empty data directory only |
| mount | `/var/lib/postgresql/data` | `issuer-db` | shared | The named volume holding Certify's data, its signing key included (`certify.key_alias`, `certify.key_store`) |
| port | `6440:5432` | | shared | Internal |

The data lives in the named volume `issuer-db` (Docker names it `vc-stack_issuer-db`), so a redeploy, or a `down` then `up`, keeps Certify's signing key and its `did:key`. `bootstrap.sh --wipe` and the Deploy workflow's `wipe` remove it and renew both, and a changed `certify_seed.sql` still needs that wipe, since the seed runs on an empty data directory only. The key is in two places that move together or not at all: this volume's `key_alias` and `key_store` rows, and the master-key keystore under `vc-stack/data/CERTIFY_PKCS12/`. Verify and Demo bring their own Postgres.

### `certify`

Runs as `root` with `host.docker.internal` mapped to the host (the local context URLs use that name).

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `container_user` | | shared | `mosip` |
| env | `active_profile_env` | | shared | `default, installation`: loads `certify-default.properties` and the installation's `certify-installation.properties` |
| env | `SPRING_CONFIG_NAME` | | shared | `certify` |
| env | `SPRING_CONFIG_LOCATION` | | shared | `/home/mosip/config/` |
| env | `enable_certify_artifactory` | | shared | `false`: configuration from the mounts, nothing downloaded |
| env | `download_hsm_client` | | shared | `false`; a PKCS#11 deployment changes it (ask 2) |
| env | `mosip_certify_domain_url` | | environment | From `CERTIFY_PUBLIC_BASE_URL`: the credential issuer and the host of every status-list URL |
| env | `CERTIFY_DID` | | environment | The properties' `did-url`, Certify's DID (a credential's issuer, `did.json`'s id): the live `did:key`, which `bootstrap.sh --did-refresh` writes to `vc-stack/.env`; the seed's placeholder until then |
| env | `CERTIFY_RECORD_URL` | | environment | The properties' `mosip.certify.adapter.record-url`, passed only when `vc-stack/.env` sets it; unset, the properties fall back to the Mock Adapter's record URL |
| env | `MOSIP_CERTIFY_GATEWAY_ENABLED` | | environment | The plugin's switch over the properties' `true`, passed only when `vc-stack/.env` sets it; the no-Gateway forms set it to `false` |
| env | `MOSIP_CERTIFY_GATEWAY_URL` | | environment | The Gateway's URL over the properties' `http://gateway:8000`, passed only when `vc-stack/.env` sets it; the no-Gateway forms set it to `NO GATEWAY` |
| env_file | `deploy/<name>/authorization-server.env` | | installation | The Authorization Server's five settings ([Authorization Server](#authorization-server)), each overridable in `vc-stack/.env` |
| env | `AUTH_SERVER_ISSUER` | | environment | The properties' authorization URL and issuer URI |
| env | `AUTH_SERVER_JWKS_URL` | | environment | The properties' JWK set URI |
| env | `AUTH_SERVER_TOKEN_ENDPOINT` | | environment | Not read by Certify |
| env | `AUTH_SERVER_PUBLIC_URL` | | environment | Not read by Certify |
| env | `AUTH_SERVER_WALLET_CLIENT_ID` | | environment | The first of the properties' allowed audiences |
| mount | `/home/mosip/config/certify-default.properties` | `vc-stack/config/certify-default.properties` | shared | Base settings: database, keystore (type, path, password), cache, status list |
| mount | `/home/mosip/config/certify-installation.properties` | `deploy/<name>/certify-installation.properties` | installation | The per-instance properties: the Authorization Server keys read from the settings (authorization URL, issuer URI, JWK set URI, and the allowed audiences: the wallet client, the in-network credential endpoints and `<CERTIFY_PUBLIC_BASE_URL>/v1/certify/issuance/credential`), the plugin's ten keys including the switch and the Gateway token, the issuer display, `did-url`, the indexed mappings (the plugin's trace keys `tokenSub` and `tokenClientId` among them). `bootstrap.sh` rewrites its `did-url` line after a fresh keystore |
| mount | `/home/inji/CERTIFY_PKCS12` | `vc-stack/data/CERTIFY_PKCS12` | shared | The keystore directory; Certify creates `local.p12`, the signing key, on first start (git-ignored; ask 2) |
| mount | `/home/mosip/config/vp_request_config.json` | `vc-stack/config/vp_request_config.json` | shared | Stock Certify file |
| mount | `/home/mosip/config/certify-logback.xml` | `deploy/base/certify-logback.xml` | shared | Certify's logging config, Spring Boot's own and nothing added ([Certify's logs](#certifys-logs)) |
| mount | `/var/log/certify` | `certify-logs` | installation | The named volume holding the application log and Tomcat's access log ([Certify's logs](#certifys-logs)) |
| mount | `/home/inji/additional_jars/issuer-data-provider-plugin.jar` | `vc-stack/plugins/issuer-data-provider-plugin.jar` | shared | The plugin jar, a single read-only file ([Plugin jar](#plugin-jar)) |
| port | `9090:8090` | | shared | Internal: Certify directly, every API |

### `certify-nginx`

It serves Certify's public paths and its own `vp_request_config.json`. It is no longer Mimoto's config server or issuer-list host; those are `public-gateway`'s, in Demo.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/etc/nginx/conf.d/default.conf` | `vc-stack/certify-nginx.conf` | shared | Routes `/v1/certify/`, `/.well-known/did.json` and `/.well-known/openid-credential-issuer` to Certify, `/contexts/` to `vdr`, and `/vp_request_config.json` to the file below. Its access log records `Authorization` headers (format `authdebug`), which a deployment drops |
| mount | `/config/server/vp_request_config.json` | `vc-stack/config/vp_request_config.json` | shared | Read-only; Certify's `mosip.certify.vp-request.config-file-url` |
| port | `9091:80` | | shared | Internal: the ingress carries the public paths ([Ingress the Issuer needs](#ingress-the-issuer-needs)). The Portal calls it in the network, `bootstrap.sh` and `issuer-smoke.sh` on the host. Never public beyond those paths: `/v1/certify/` forwards every Certify API |

### `vdr`

No host port; reached through `certify-nginx`'s `/contexts/` (and, on transcript-demo, `public-gateway`'s).

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/usr/share/nginx/html/contexts` | `src/vc-lab/contexts` | shared | Read-only; every installation's JSON-LD contexts, served under `/contexts/` |

### Cache and scaling

One pod per Certify instance, because two things live in the pod. The cache: with `spring.cache.type=simple`, as committed in `certify-default.properties`, Certify keeps issuance state in the pod's memory, not shared between pods. The keystore: with PKCS12, Certify reads `local.p12` from its keystore mount (`/home/inji/CERTIFY_PKCS12`, from `vc-stack/data/CERTIFY_PKCS12`) and creates it when it is missing, so a pod with its own empty mount signs with a different key and `did:key`. If infra scales Certify, both move out of the pod: the cache to Redis (`spring.cache.type=redis` and the `spring.data.redis.*` keys of the same file, today placeholders; Compose runs no Redis), and the keystore to one file every pod of the instance mounts, or to an HSM through PKCS#11 (ask 2). The Gateway keeps no state in memory.

A second Certify instance (another token issuer or data-provider plugin) is a second `certify` and `certify-nginx` pair with its own properties file; this chain runs one instance per installation.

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
| `server.tomcat.accesslog.enabled` | `true` | Tomcat's access log, in its default pattern: one line per call to Certify |
| `server.tomcat.accesslog.directory` | `/var/log/certify` | On the volume |
| `server.tomcat.accesslog.max-days` | `90` | Files older than 90 days are deleted. There is no size cap |
| `server.tomcat.accesslog.buffered` | `false` | A line is on disk when the call returns |
| `management.endpoints.web.exposure.include` | `health` | The actuator serves only health: not `/actuator/logfile`, which would serve the log file, nor `/actuator/loggers`, which could switch the issue lines off |
| `management.endpoint.env.show-values` | `NEVER` | The env endpoint, if ever exposed, masks every value |

No `logging.level` is set, so `LedgerUtils` and `DatabaseStatusListIndexProvider` log at INFO. Their lines at issue are the log of who was issued which credential.

In `compose.certify.yaml`:

- **The volume** `certify-logs`, named `${COMPOSE_PROJECT_NAME}_certify-logs_${INSTALLATION}` like the database's and mounted at `/var/log/certify`. Every Compose entry point reaches the same volume, and two Installations on one host never share one. `deploy.sh --wipe` deletes it with the database. Certify writes it as `root`, since the image's own user can't write to a new volume.
- **Docker's log limits** on `certify`: `logging: {driver: json-file, options: {max-size: 50m, max-file: "5"}}`, so Docker's copy of the console log stays under 250 MB.

### Fixtures to replace

Every committed value below is a local or CI fixture; a deployment replaces each one.

| Fixture | Where it is read | Committed value |
|---|---|---|
| Postgres superuser password | `database` (`POSTGRES_PASSWORD`), Certify (`spring.datasource.password` in `certify-default.properties`) | `postgres` |
| The Portal's database role's password | `database` and `demo-app` (`CERTIFY_DB_PASSWORD`, from `.env`) | `certify_reader_local` in `.env.example` |
| Certify's keystore password | Certify, `mosip.kernel.keymanager.hsm.keystore-pass` in `certify-default.properties`, for the keystore in `vc-stack/data/CERTIFY_PKCS12/` (ask 2) | `local` |
| Certify's Redis password | Certify, `spring.data.redis.password` in `certify-default.properties`, read only if the deployment scales Certify with Redis (`spring.cache.type=redis`); the committed `spring.cache.type=simple` never connects, and Compose runs no Redis | `redis` |
| The `credential_config` seed | `installations/<name>/certify_seed.sql`: its context URLs are the local `http://host.docker.internal:9098/contexts/<type>/v1.json` and its issuer id a `did:key` that `bootstrap.sh` refreshes ([URLs](#urls-in-credentials-or-fetched-by-verifiers)) | Local URLs |
| The mock VDR | `vdr`, the static contexts, until Jo's VDR | `vc-lab/contexts/` |
| Development modes | `certify-nginx`'s `Authorization` logging | On |

## Gateway

**Deploy:** `vc-stack/gateway/` (`vc-stack/gateway/compose.yaml`; the full stack and `vc-stack/issuer-dev.yaml` both include it beside the Issuer).

The Gateway is the optional Approval gate: with the gate on, Certify's Data-provider plugin asks its `POST /evaluations` before it fetches a record (`contracts.md` section 2a). It is its own folder so a stack without it leaves the folder out. Every service it depends on is in the folder, so it runs alone.

**Needs from the other deployments:**

- **The Adapter**: `GATEWAY_ELIGIBILITY_URL`, the whole URL of the student's eligibility with `{sub}` where the Gateway puts the request's `sub`, set per environment in `vc-stack/.env`: infra's Adapter once it serves eligibility, which it does not yet. The installation's `gateway.env` defaults it to the Mock Adapter's, `http://adapter:8000/student/{sub}/eligibility`. A URL that is not `http(s)` or holds no `{sub}` stops the Gateway at startup; with no Adapter answer, the Gateway answers `502 gateway_error`.
- **The Gateway token** is shared with the Issuer: `GATEWAY_AUTH_TOKEN` equals the plugin's `mosip.certify.gateway.auth-token`, which Certify holds. Nothing else holds it.
- **The Authorization Server and URLs**: neither.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `gateway` | The Gateway (checklist runner) | built from `src/gateway/Dockerfile` | yes |

### Compose variables

Compose substitutes these from `vc-stack/.env`, in the Compose file and in the installation's `gateway.env`.

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `INSTALLATION` | the `gateway.env` path | none, required | `ait` or `hackathon` |
| `GATEWAY_ELIGIBILITY_URL` | `gateway`, through `gateway.env` | `http://adapter:8000/student/{sub}/eligibility`, the Mock Adapter | infra's Adapter's eligibility URL, once it serves one |

### `gateway`

No host port; reached as `http://gateway:8000`. Its startup touches nothing external.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env_file | `deploy/<name>/gateway.env` | | installation | The Gateway's three settings below |
| env | `GATEWAY_ENABLED_SCOPES` | | installation | Space-separated scopes the Gateway serves |
| env | `GATEWAY_ELIGIBILITY_URL` | | environment | The Mock Adapter's `http://adapter:8000/student/{sub}/eligibility` unless `vc-stack/.env` sets it; infra's Adapter's when the Mock Adapter is dropped (`contracts.md` section 2b) |
| env | `GATEWAY_AUTH_TOKEN` | | installation | Secret: equals the plugin's `mosip.certify.gateway.auth-token` |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| The Gateway's shared bearer token | The Gateway, `GATEWAY_AUTH_TOKEN` in `gateway.env`; Certify's plugin, `mosip.certify.gateway.auth-token` in `certify-installation.properties`. Both must be equal; one per installation | `dev-only-<name>-gateway-token` |

## Verify

**Deploy:** `vc-stack/verify/` (`vc-stack/verify/compose.yaml`).

Inji Verify: the verifier service, the Verify UI and the service's own Postgres. Every service it depends on is in the folder, so it runs alone.

**Needs from the other deployments:**

- **URLs**: the service fetches what a credential names, the JSON-LD contexts (`<CERTIFY_PUBLIC_BASE_URL>/contexts/`) and the status list (`<CERTIFY_PUBLIC_BASE_URL>/v1/certify/credentials/status-list/`), so it must reach the Issuer's ingress hostname. Locally it resolves `host.docker.internal` to the host, where `public-gateway` publishes `9098`.
- **The Authorization Server and the Gateway token**: neither.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `verify-database` | Postgres: Verify's database | `postgres:15` | yes |
| `verify-service` | Verifier service (Inji Verify) | `injistack/inji-verify-service:0.17.0` | yes |
| `verify-ui` | Verify UI (Inji Verify) | `injistack/inji-verify-ui:0.17.0` | yes |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `INJI_VERIFY_PUBLIC_BASE_URL` | `verify-service` | `http://localhost:9095` | the verifier service's URL |
| `INJI_VERIFY_DID_URI` | `verify-service`, `verify-ui` | `did:web:localhost%3A9095:v1:verify` | the verifier's DID |
| `INJI_VERIFY_DID_PUBLIC_KEY_URI` | `verify-service` | `did:web:localhost%3A9095:v1:verify#key-0` | the verifier's key id |
| `INJI_VERIFY_REDIRECT_URI` | `verify-service` | `http://localhost:4007` | the Verify UI's public URL |

`INJI_VERIFY_URL` (the Verify UI's public URL) is Demo's, for the Portal's links.

### `verify-database`

No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_USER` | | shared | `postgres` |
| env | `POSTGRES_PASSWORD` | | shared | Secret, committed test-only ([Fixtures to replace](#fixtures-to-replace-1)) |
| mount | `/docker-entrypoint-initdb.d/verify_init.sql` | `vc-stack/verify_init.sql` | shared | Verify's database; runs on an empty data directory only |

### `verify-service`

Runs as `root` with `host.docker.internal` mapped to the host (it fetches the local context URLs).

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `active_profile_env` | | shared | `default` |
| env | `DATABASE_HOST` | | shared | `verify-database` |
| env | `DATABASE_PORT` | | shared | `5432` |
| env | `DATABASE_NAME` | | shared | `inji_verify` |
| env | `DATABASE_SCHEMA` | | shared | `verify` |
| env | `DATABASE_USERNAME` | | shared | `postgres` |
| env | `DATABASE_PASSWORD` | | shared | Secret, committed test-only |
| env | `INJI_VP_REQUEST_LONG_POLLING_TIMEOUT` | | shared | `55000` |
| env | `INJI_VP_SUBMISSION_BASE_URL` | | environment | `<INJI_VERIFY_PUBLIC_BASE_URL>/v1/verify` |
| env | `INJI_DID_VERIFY_URI` | | environment | From `INJI_VERIFY_DID_URI` |
| env | `INJI_DID_VERIFY_PUBLIC_KEY_URI` | | environment | From `INJI_VERIFY_DID_PUBLIC_KEY_URI` |
| env | `INJI_KEYSTORE_FILE_PASS` | | shared | Secret, committed test-only |
| env | `INJI_VERIFY_REDIRECT_URI` | | environment | The Verify UI's URL |
| env | `INJI_VERIFY_CLAIMS_WITH_META_DATA` | | shared | Stock list |
| port | `9095:8080` | | shared | Internal |

### `verify-ui`

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `DEFAULT_TITLE` | | shared | `Inji Verify` |
| env | `DEFAULT_LANG` | | shared | `en` |
| env | `INTERNET_CONNECTIVITY_CHECK_ENDPOINT` | | shared | `https://dns.google/` |
| env | `INTERNET_CONNECTIVITY_CHECK_TIMEOUT` | | shared | `10000` |
| env | `OVP_QR_HEADER` | | shared | `INJI_OVP://payload=` |
| env | `VERIFIABLE_CLAIMS_CONFIG_URL` | | shared | `/assets/config.json`, the mount below |
| env | `VP_SUBMISSION_SUPPORTED` | | shared | `false` |
| env | `CLIENT_ID` | | shared | `inji-verify-ui` |
| env | `CLIENT_ID_DID` | | environment | From `INJI_VERIFY_DID_URI` |
| env | `DISPLAY_TIMEOUT` | | shared | `120000` |
| env | `VERIFY_SERVICE_API_URL` | | shared | `/v1/verify`, which the UI's nginx proxies to `verify-service` |
| mount | `/usr/share/nginx/html/assets/config.json` | `vc-stack/config/verify-config.json` | shared | The claim types the UI offers to request; lists the transcript, no hackathon type |
| port | `4007:8000` | | shared | Public: the Verify UI |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| Postgres superuser password | `verify-database` (`POSTGRES_PASSWORD`), `verify-service` (`DATABASE_PASSWORD`) | `postgres` |
| Verify's keystore password | `verify-service`, `INJI_KEYSTORE_FILE_PASS` | `mosip` |
| The `INJI_VERIFY_*` defaults | The Compose variables above | `localhost` URLs and a `did:web` on `localhost:9095` |

## Mock Adapter

**Deploy:** `vc-stack/mock-adapter/` (`vc-stack/mock-adapter/compose.yaml`).

The mock Adapter serves records to Certify's Data-provider plugin and eligibility attributes to the Gateway (`contracts.md` section 2b), read-only, from the installation's CSV. It is its own folder because issuer-dev needs it until infra's Adapter serves both the record and the eligibility; it serves no eligibility yet. Dropping it means removing the folder from `issuer-dev.yaml` and pointing `CERTIFY_RECORD_URL` and `GATEWAY_ELIGIBILITY_URL` at infra's Adapter.

**Needs from the other deployments:** nothing. Certify's plugin in the Issuer and the Gateway are its only callers, as `http://adapter:8000` on the shared Docker network, and the Adapter holds no token and no Authorization Server setting.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `adapter` | The mock data adapter | built from `src/adapter/Dockerfile` | yes, until infra's Adapter serves credential data |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `INSTALLATION` | the per-installation mount | none, required | `ait` or `hackathon` |

### `adapter`

No host port; reached as `http://adapter:8000`.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `ADAPTER_CSV` | | shared | `/data/student_identity_data.csv` |
| mount | `/data` | `deploy/<name>/adapter` | installation | Read-only; the CSV is read on every request, so an edit needs no restart |

### Fixtures to replace

| Fixture | Where it is read | Committed value |
|---|---|---|
| The CSV, its whole content | `installations/<name>/adapter/student_identity_data.csv` | `ait`: generated from `src/portal/fixtures/students.json` (committed), one row per degree; `hackathon`: the committed roster, edited by hand |

The Mock Adapter itself is the fixture: the real Adapter (`contracts.md` section 2b) replaces it by changing `CERTIFY_RECORD_URL` and `GATEWAY_ELIGIBILITY_URL`.

## Demo

**Deploy:** `vc-stack/demo/` (`vc-stack/demo/compose.yaml`).

Everything the demo needs besides the Issuer, Verify and the Adapter: the stand-in Keycloak and its nginx, the Portal, Mimoto, Inji Web and the public gateway, with Mimoto's own Postgres. Mimoto, Inji Web and the Keycloak containers are the local test harness; the Portal and the public gateway are what transcript-demo shows. It needs the Issuer, so it does not run alone.

**Needs from the other deployments:**

- **The Issuer's services**, by name on the shared Docker network: `certify-nginx` (the Portal's issuer-metadata, status-list, revoke and restore calls and its student side's ledger search; Mimoto's metadata fetch; `public-gateway`'s `/.well-known/` route), `database` (the Portal's staff pages read Certify's ledger table as `certify_reader`, [The Portal's database role](#the-portals-database-role)), `certify` (`public-gateway`'s `/v1/certify/` route), `vdr` (`/contexts/`) and, from Verify, `verify-service` (`/v1/verify/`). `public-gateway` starts only after those exist.
- **The Authorization Server**: `authorization-server.env`, the same five settings the Issuer reads, so Demo holds the same values (the stand-in's by default).
- **URLs**: `CERTIFY_PUBLIC_BASE_URL`, read by the issuer-list render, and `INJI_VERIFY_URL`, the Verify UI's public URL, for the Portal's links.
- **The Gateway token**: not needed.

### Services

| Compose service | Component | Image | Deployed |
|---|---|---|---|
| `demo-database` | Postgres: Mimoto's database | `postgres:15` | no: local test harness |
| `mimoto-service` | Mimoto | `injistack/mimoto:0.21.0` | no: local test harness |
| `inji-web` | Inji Web | `injistack/inji-web:0.16.0` | no: local test harness |
| `keycloak-server` | Keycloak, the Authorization Server's stand-in | `quay.io/keycloak/keycloak:24.0` | yes, until the campus server |
| `keycloak` | Keycloak's nginx | `nginx:stable` | yes, until the campus server |
| `public-gateway` | Public gateway (nginx), and Mimoto's config server | `nginx:stable` | yes |
| `demo-app` | The Portal (still named `demo-app` in Compose) | built from `src/portal/Dockerfile` | yes |

### Compose variables

| Variable | Used by | Local default | A deployment sets |
|---|---|---|---|
| `INSTALLATION` | every per-installation mount and env file; `demo-app` | none, required | `ait` or `hackathon` |
| `CERTIFY_PUBLIC_BASE_URL` | `demo-app` | `http://certify-nginx` | The Issuer's: the ingress's hostname (ask 1) |
| `AUTH_SERVER_ISSUER` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_JWKS_URL` | through `authorization-server.env`; not read by Demo | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_TOKEN_ENDPOINT` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_PUBLIC_URL` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `AUTH_SERVER_WALLET_CLIENT_ID` | `demo-app`, through `authorization-server.env` | the stand-in realm's | the Issuer's value |
| `KEYCLOAK_DOCKER_AUTH_SERVER` | `keycloak-server` (`--hostname-url`); the stand-in values of `AUTH_SERVER_ISSUER` and `AUTH_SERVER_TOKEN_ENDPOINT` | `http://keycloak:8080` | the stand-in's issuer base; its tokens carry `iss=<this>/realms/<realm>` |
| `KEYCLOAK_INTERNAL_BASE_URL` | the stand-in value of `AUTH_SERVER_JWKS_URL` | `http://host.docker.internal:9080` | a URL from which Certify fetches the stand-in realm's keys |
| `KEYCLOAK_PUBLIC_BASE_URL` | `keycloak-server` (`--hostname-admin-url`), `keycloak`, `mimoto-service`; the stand-in value of `AUTH_SERVER_PUBLIC_URL` | `http://localhost:9080` | the stand-in Keycloak's browser-facing URL |
| `INJI_WEB_URL` | `mimoto-service`, `inji-web`, `demo-app` | `http://localhost:4004` | test harness only |
| `INJI_VERIFY_URL` | `demo-app` | `http://localhost:4007` | the Verify UI's public URL |
| `CERTIFY_DB_PASSWORD` | `demo-app` | `certify_reader_local` (`.env.example`) | the same value the Issuer's `database` gets ([The Portal's database role](#the-portals-database-role)) |

### Authorization Server, as Demo reads it

Demo reads the same file as the Issuer ([Authorization Server](#authorization-server) lists the five settings and their values). `demo-app` uses the issuer and the public URL for the sign-out link and the phone metadata, the token endpoint for the issuer-list render and the smoke's token request (`vc-stack/issue_and_verify.py` runs in this image), and the wallet client for the sign-out link and the render. The stand-in Keycloak serves the realm from `installations/<name>/keycloak-realm.json`; an installation pointed at another server keeps these containers running unused.

### `demo-database`

No host port.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `POSTGRES_USER` | | shared | `postgres` |
| env | `POSTGRES_PASSWORD` | | shared | Secret, committed test-only ([Fixtures to replace](#fixtures-to-replace-3)) |
| mount | `/docker-entrypoint-initdb.d/mimoto_init.sql` | `vc-stack/mimoto_init.sql` | shared | Mimoto's database (test harness); runs on an empty data directory only |

### `mimoto-service`

Test harness, not deployed.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `container_user` | | shared | `mosip` |
| env | `active_profile_env` | | shared | `default` |
| env | `SPRING_CONFIG_NAME` | | shared | `mimoto` |
| env | `SPRING_CONFIG_LOCATION` | | shared | `/home/mosip/` |
| env | `SPRING_CLOUD_BOOTSTRAP_LOCATION` | | shared | The bootstrap properties mount; its config-server URI is `http://public-gateway:8080/` |
| env | `oidc_p12_password` | | shared | The OIDC keystore's password (harness) |
| env | `WALLET_BINDING_PARTNER_API_KEY` | | shared | Dummy value |
| env | `SPRING_DATASOURCE_URL` | | shared | `jdbc:postgresql://demo-database:5432/inji_mimoto` |
| env | `POSTGRES_USER` | | shared | `postgres` |
| env | `POSTGRES_PASSWORD` | | shared | The superuser's password |
| env | `GOOGLE_OAUTH_CLIENT_ID` | | shared | Dummy value |
| env | `GOOGLE_OAUTH_CLIENT_SECRET` | | shared | Dummy value |
| env | `SPRING_CLOUD_LOADBALANCER_ENABLED` | | shared | `false` |
| env | `SPRING_CLOUD_DISCOVERY_ENABLED` | | shared | `false` |
| env | `KEYCLOAK_EXTERNAL_URL` | | environment | From `KEYCLOAK_PUBLIC_BASE_URL` |
| env | `MOSIP_INJI_WEB_URL` | | environment | From `INJI_WEB_URL` |
| env | `MOSIP_SECURITY_ORIGINS` | | environment | From `INJI_WEB_URL` |
| mount | `/home/mosip/mimoto-default.properties` | `vc-stack/config/mimoto-default.properties` | shared | |
| mount | `/home/mosip/mimoto-bootstrap.properties` | `vc-stack/config/mimoto-bootstrap.properties` | shared | |
| mount | `/home/mosip/mimoto-issuers-config.json` | `deploy/<name>/mimoto-issuers-config.json` | installation | Rendered from the installation's template (git-ignored) |
| mount | `/home/mosip/mimoto-trusted-verifiers.json` | `vc-stack/config/mimoto-trusted-verifiers.json` | shared | |
| mount | `/home/mosip/certs/oidckeystore.p12` | `vc-stack/certs/oidckeystore.p12` | shared | Generated by `bootstrap.sh` (git-ignored) |
| port | `9099:8099` | | shared | Internal; not deployed |

### `inji-web`

Test harness, not deployed.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `DEFAULT_LANG` | | shared | `en` |
| env | `MIMOTO_URL` | | environment | `<INJI_WEB_URL>/v1/mimoto` |
| mount | `/home/mosip/mimoto-default.properties` | `vc-stack/config/mimoto-default.properties` | shared | |
| mount | `/home/mosip/mimoto-issuers-config.json` | `deploy/<name>/mimoto-issuers-config.json` | installation | |
| mount | `/home/mosip/mimoto-trusted-verifiers.json` | `vc-stack/config/mimoto-trusted-verifiers.json` | shared | |
| mount | `/etc/nginx/conf.d/default.conf` | `vc-stack/nginx.conf` | shared | |
| port | `4004:3004` | | shared | Internal; not deployed |

### `keycloak-server`

Command, as in Compose: `start-dev --import-realm --hostname-strict=true --hostname-url=<KEYCLOAK_DOCKER_AUTH_SERVER> --hostname-port=9080 --hostname-admin-url=<KEYCLOAK_PUBLIC_BASE_URL> --proxy=edge --proxy-headers=xforwarded`. The issuer comes from `--hostname-url`, the admin console's URL from `--hostname-admin-url`; Keycloak runs behind its nginx (`--proxy=edge`, trusting its `X-Forwarded-*` headers). `start-dev` is Keycloak's development mode; Keycloak stands in for the campus Authorization Server, and how it runs in production is infra's.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `KEYCLOAK_ADMIN` | | shared | Secret, committed test-only |
| env | `KEYCLOAK_ADMIN_PASSWORD` | | shared | Secret, committed test-only |
| mount | `/opt/keycloak/data/import/realm.json` | `vc-stack/certs/keycloak-realm.json` | shared | Imported on start; a changed realm needs the container recreated. `bootstrap.sh` writes it from `installations/<name>/keycloak-realm.json` with the Mimoto keystore's `wallet-demo` certificate; the committed realm is a fixture ([Fixtures to replace](#fixtures-to-replace-3)) |

### `keycloak`

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `KEYCLOAK_PUBLIC_BASE_URL` | | environment | Substituted into the template by nginx's entrypoint |
| mount | `/etc/nginx/templates/default.conf.template` | `vc-stack/keycloak-nginx.conf.template` | shared | Proxies Keycloak and rewrites its browser URLs to the public one |
| port | `9080:8080` | | shared | Public: the Authorization Server |

### `public-gateway`

Two servers. Port 80 is the ingress of transcript-demo: it routes `/contexts/` to `vdr`, `/v1/certify/` to `certify`, `/.well-known/` to `certify-nginx`, `/realms/` to `keycloak`, `/v1/verify/` to `verify-service` and `/v1/mimoto/` to Mimoto, so it is the Issuer's ingress there ([Ingress the Issuer needs](#ingress-the-issuer-needs)). Port 8080 has no host binding and stays in the Docker network: it is Mimoto's Spring config server and file store (`mimoto-bootstrap.properties`), serving `vc-stack/config` and the installation's issuer list.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| mount | `/etc/nginx/conf.d/default.conf` | `vc-stack/public-gateway-nginx.conf` | shared | Both servers |
| mount | `/etc/nginx/mobile/public-gateway-mobile.conf` | `vc-stack/config/public-gateway-mobile.conf` | shared | Phone-only locations for the Inji mobile wallet, rendered for an installation that carries the template (`ait`); test harness |
| mount | `/etc/nginx/mobile/mimoto-issuers-mobile.json` | `vc-stack/config/mimoto-issuers-mobile.json` | shared | The phone's issuer list, rendered with the file above; test harness |
| mount | `/config/server` | `vc-stack/config` | shared | Read-only; served at `/` on port 8080 to Mimoto: the shared configuration, including `certify-default.properties` with the keystore and database passwords. Never public |
| mount | `/config/installation/mimoto-issuers-config.json` | `deploy/<name>/mimoto-issuers-config.json` | installation | Read-only; Mimoto's issuer list at `/mimoto-issuers-config.json` on port 8080 (test harness) |
| port | `9098:80` | | shared | Public: Certify's public base URL and the JSON-LD contexts, for the paths of the [Ingress allowlist](#ingress-allowlist) only |

### `demo-app`

The Portal. Its image already contains `src/portal/`; the source mounts and uvicorn's `--reload` are for local development, and the `vc-stack/config` and `installations` mounts let `run-demo.sh` render the issuer lists in this container. Nothing it keeps is persistent: the request database is a file inside the container, lost when the container is recreated.

| Kind | Name | Source | Scope | Notes |
|---|---|---|---|---|
| env | `AIT_DEMO_DB` | | shared | Not set: the request database (SQLite) is the Portal's default, `/app/demo_requests.db` inside the container |
| env | `INJI_WEB_URL` | | environment | Student deep links (test harness) |
| env | `INJI_VERIFY_URL` | | environment | Links to the Verify UI |
| env | `CERTIFY_PUBLIC_BASE_URL` | | environment | Read only by the issuer-list render |
| env | `INSTALLATION` | | installation | Which directory the render writes into |
| env_file | `deploy/<name>/authorization-server.env` | | installation | The Authorization Server's five settings ([Authorization Server](#authorization-server)), each overridable in `vc-stack/.env` |
| env | `AUTH_SERVER_ISSUER` | | environment | The issuer-list render (phone metadata) |
| env | `AUTH_SERVER_JWKS_URL` | | environment | Not read |
| env | `AUTH_SERVER_TOKEN_ENDPOINT` | | environment | The issuer-list render, and the smoke's token request (`vc-stack/issue_and_verify.py` runs in this image) |
| env | `AUTH_SERVER_PUBLIC_URL` | | environment | The sign-out link, and the issuer-list render (phone metadata) |
| env | `AUTH_SERVER_WALLET_CLIENT_ID` | | environment | The sign-out link, and the issuer-list render |
| env_file | `deploy/<name>/portal.env` | | installation | The Portal's own settings, the seven below; values in [Per-installation settings](#per-installation-settings). None has a default: the Portal refuses to start without one, naming it |
| env | `PORTAL_TIME_ZONE` | | installation | The IANA time zone every Portal time shows in, labelled with the zone's abbreviation |
| env | `PORTAL_SEARCHABLE_FIELDS` | | installation | The fields staff search issued credentials by, comma-separated, the first the page's default. They equal the names of the installation's `mosip.certify.indexed-mappings.*` properties, since Certify searches only those; `tests/test_installations.py` fails when they differ |
| env | `CERTIFY_BASE_URL` | | installation | Certify's API through its nginx on Certify's network (`certify-network`, named `${COMPOSE_PROJECT_NAME}-certify-net`), which the Portal joins: `http://certify-nginx/v1/certify`. The issuer metadata, status lists, the revoke and restore call, and the student side's ledger search |
| env | `CERTIFY_DID_URL` | | installation | Certify's DID document, where the Portal reads the issuer's `did:key` for the student side's ledger search: `http://certify-nginx/.well-known/did.json` |
| env | `CERTIFY_DB_HOST` | | installation | Certify's database, by its name on Certify's network: `database` (port 5432). The staff pages read the ledger table there ([The Portal's database role](#the-portals-database-role)) |
| env | `CERTIFY_DB_NAME` | | installation | `inji_certify` |
| env | `CERTIFY_DB_USER` | | installation | `certify_reader`, the role `scripts/deploy.sh` creates |
| env | `CERTIFY_DB_PASSWORD` | | environment | That role's password, from `.env`, the same value the `database` container gets. Not in `portal.env`. The Portal refuses to start without it, naming it |
| mount | `/demo/src/portal` | `src/portal` | shared | Development only |
| mount | `/demo/scripts` | `scripts` | shared | Development only |
| mount | `/demo/vc-stack/config` | `vc-stack/config` | shared | Render output (phone-only files) |
| mount | `/demo/deploy` | `deploy` | shared | Render output (`mimoto-issuers-config.json`) |
| port | `4100:4100` | | shared | Public: the Portal |

#### The Portal's database role

The Portal's staff pages, the search on `/registrar` and the "All credentials" page at `/registrar/credentials`, read Certify's `certify.ledger` table directly, as the role `certify_reader`. Everything else the Portal reads from Certify goes through Certify's API at `CERTIFY_BASE_URL`: the issuer metadata, the status lists, the revoke and restore call, and the student side's ledger search.

- **The role and its grants.** `deploy/base/certify_reader.sql` creates `certify_reader` when it is missing, then, on every run, sets `LOGIN` with the password `CERTIFY_DB_PASSWORD` and these grants: `CONNECT` on `inji_certify`, `USAGE` on schema `certify`, and `SELECT` on six columns of `certify.ledger` only (`id`, `credential_id`, `issuance_date`, `credential_type`, `indexed_attributes`, `credential_status_details`), after taking back any other right on that table. It also revokes `TEMP` on `inji_certify` from `PUBLIC`. Two Postgres defaults stay: `PUBLIC`'s `CONNECT` on the server's other databases, and every role's reads of the system catalogs.
- **The deploy step.** `scripts/deploy.sh` runs that file on every run, after it starts the services: it waits for `database` to be healthy (`docker compose up -d --wait database`, which needs Compose 2.1 or newer), then pipes the file into `psql` in that container as `POSTGRES_USER`, and logs `certify_reader is up to date.` A fresh database, an existing one and a changed password all end the same way. A missing or empty `CERTIFY_DB_PASSWORD` stops the deploy at its first step, before any container is touched: `scripts/check-env.sh` lists it as critical and names it. The role isn't created by `docker-entrypoint-initdb.d`, which runs on an empty data directory only.
- **The role check.** `scripts/reader-role-check.sh` connects to `inji_certify` as `certify_reader`, with the password the `database` container got, by the database's name on Certify's network (the image trusts its socket and `127.0.0.1` without a password, so only that path checks it). It prints a `PASS` or `FAIL` line for each of these, then `RESULT PASS` or `RESULT FAIL` and exits 0 or 1: `current_user` is `certify_reader`; `SELECT` of the six columns works; `SELECT` of `certify.credential_config` is refused; `INSERT` into `certify.ledger` is refused; `CREATE TEMP TABLE` is refused; a wrong password is refused. `scripts/reader-role-check.sh psql` runs the same checks with the `psql` on `PATH`, `PGHOST` and `PGPORT` choosing the server and `CERTIFY_DB_PASSWORD` from the environment, as CI does.
- **The Portal's side.** The four `CERTIFY_DB_*` settings above; without one, the Portal refuses to start, naming it. It connects with a 5-second connect timeout and a 10-second statement timeout. When the table can't be read, the staff page says "The credential list can't be read right now" and no more, and the request queue on `/registrar` still shows. The database's error, which names its host and the role, goes to the Portal's log (`docker compose logs demo-app`), as `The ledger table can't be read: ...`.
- **Who can reach it.** The "All credentials" page lists every issued credential with the Installation's searchable fields (for `ait`, the student's `tokenSub`, `registrationNo` and `fullName` among them) to anyone who picks a registrar persona, which has no password. Thas accepts this only with the Portal kept off any public address until the real sign-in (issuer-v0.1 ticket 17).

#### Reverting to Certify's API

If the Portal loses database access, the staff search goes back to PR 30's search through Certify's API. That search is still in the code, at `GET /registrar/api-search`, behind the same registrar sign-in, linked from no page, and `src/portal/test_search.py` tests it there. The revert is one code change:

1. **Point the staff search back at the API.** In `src/portal/main.py`, `_registrar_page` sets `api_source` on both pages, not only on `/registrar/api-search`, and `_ledger_search` goes. The search then matches the exact value, with one table per configuration and no paging, and the page says so. `src/portal/test_ledger_search.py` goes, and `test_search.py`'s searches point at `/registrar` again.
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
| The `smoke` client | Each realm, `keycloak-realm.json`: a public client with a direct-access grant, used only by `vc-stack/issue_and_verify.py` through `smoke.sh`. Infra disables or removes it where it decides | Present in both realms |
| Realm users | `keycloak-realm.json`: one per adapter row, sequential usernames. A deployment imports a realm built from its real roster or students, with per-user passwords or federated sign-in, or points the installation at another Authorization Server ([Authorization Server](#authorization-server)); eSignet is such a change | `inji` for every user |
| The `wallet-demo` client | Each realm: allows the redirect URI and web origin `*`; a deployment lists its wallets' own | `*` |
| Keycloak's admin credentials | `keycloak-server`, `KEYCLOAK_ADMIN` and `KEYCLOAK_ADMIN_PASSWORD` | `admin` / `admin` |
| Postgres superuser password | `demo-database` (`POSTGRES_PASSWORD`), Mimoto | `postgres` |
| The Portal's client secret | None in this chain: the Portal does not sign in through OpenID Connect (`portal/auth.py` is a persona picker). Its session-cookie key, `AIT_DEMO_SESSION_SECRET`, is read by `portal/auth.py` and not set by Compose, so the committed default applies; a deployment adds it to the Portal's environment | A default in `portal/auth.py` |
| Mimoto's harness secrets (not deployed) | `mimoto-service`: `oidc_p12_password` (also `OIDC_P12_PASSWORD` in `.env`), `WALLET_BINDING_PARTNER_API_KEY`, `GOOGLE_OAUTH_CLIENT_SECRET` | Dummy values |
| Development modes | Keycloak's `start-dev`, the Portal's `--reload` and source mounts, `public-gateway`'s config server on port 8080, which serves the configuration directory, passwords included | On |

## Per-installation settings

The values in `installations/<name>/`, which every deployment above mounts; each directory's `README.md` lists its files.

| Setting | `ait` | `hackathon` |
|---|---|---|
| Stand-in Keycloak realm, the default Authorization Server ([Authorization Server](#authorization-server)) | `inji` | `hackathon` |
| Scopes | `ait_transcript_vc_ldp` | `developer_passport_vc_ldp`, `achievement_certificate_vc_ldp` |
| Credential configurations and types | `ait-transcript` (`AitTranscriptCredential`) | `developer-passport` (`DeveloperPassportCredential`), `achievement-certificate` (`AchievementCertificateCredential`) |
| JSON-LD contexts (`vc-lab/contexts/`) | `transcript/v1.json` | `developer-passport/v1.json`, `achievement/v1.json` |
| Adapter CSV (`adapter/student_identity_data.csv`) | Generated from `src/portal/fixtures/students.json` (committed), one row per degree | The committed roster, edited by hand, one row per participant |
| Enabled Gateway types (`GATEWAY_ENABLED_SCOPES`) | `ait_transcript_vc_ldp` | `developer_passport_vc_ldp achievement_certificate_vc_ldp` |
| Gateway checks | `no_holds`, `conferred`, `zero_balance` | Developer Passport `on_roster`; Achievement `on_roster`, `winner` |
| Gateway token (`GATEWAY_AUTH_TOKEN`, equal to the plugin's `mosip.certify.gateway.auth-token`), committed test-only value | `dev-only-ait-gateway-token` | `dev-only-hackathon-gateway-token` |
| Issuer display | "AIT University Registrar" | "AIT Hackathon" |
| Wallet client; test-only client | `wallet-demo`; `smoke` | `wallet-demo`; `smoke` |
| Mimoto issuer template (local only) | `mimoto-issuers-config.json.template` (issuer id `AITUniversity`) and `public-gateway-mobile.conf.template` | `mimoto-issuers-config.json.template` (issuer id `AITHackathon`) |
| Test fixtures | `smoke.json` | `smoke.json` |
| The Portal's time zone (`portal.env`, `PORTAL_TIME_ZONE`) | `Asia/Bangkok` | `Asia/Bangkok` |
| The Portal's searchable fields (`portal.env`, `PORTAL_SEARCHABLE_FIELDS`) | `tokenSub,registrationNo,fullName,academicProgram,tokenClientId` | `tokenSub,teamId,tokenClientId` |
| The Portal's Certify URLs (`portal.env`, `CERTIFY_BASE_URL`, `CERTIFY_DID_URL`) | `http://certify-nginx/v1/certify`, `http://certify-nginx/.well-known/did.json` | the same |
| The Portal's database settings (`portal.env`, `CERTIFY_DB_HOST`, `CERTIFY_DB_NAME`, `CERTIFY_DB_USER`; the password is `CERTIFY_DB_PASSWORD` in `.env`) | `database`, `inji_certify`, `certify_reader` | the same |

## URLs in credentials or fetched by verifiers

Each needs a stable public hostname from the first real issuance (ask 1). Dev and UAT credentials are throwaway because these URLs encode the environment.

| URL | Set by | Local value | Why it must be stable |
|---|---|---|---|
| JSON-LD context, one per credential type | The template's `@context` and the row's `context` column in `installations/<name>/certify_seed.sql` | `http://host.docker.internal:9098/contexts/<type>/v1.json`, through `public-gateway` to `vdr` | Embedded in every credential; fetched by every verifier |
| Status-list URL | Certify, from `mosip_certify_domain_url` (`CERTIFY_PUBLIC_BASE_URL`) | `http://certify-nginx/v1/certify/credentials/status-list/<id>` | Embedded in every credential (`credentialStatus.statusListCredential`); fetched by every verifier for revocation |
| Issuer identifier | `CERTIFY_DID` in `vc-stack/.env` (the properties' `did-url`) and every `credential_config` row, written by `bootstrap.sh --did-refresh` from the live keystore | `did:key:…` | Embedded; a `did:key` needs no host, the `did:web` that arrives with the mock VDR publisher task resolves on its host's `/.well-known/did.json` |
| Credential issuer (OpenID4VCI) | `mosip.certify.identifier`, Certify's domain URL | `http://certify-nginx` | Wallets fetch its metadata. It is not the access tokens' audience: Certify accepts a token whose `aud` holds one of `mosip.certify.authn.allowed-audiences` in the installation's properties, which are the wallet client (`AUTH_SERVER_WALLET_CLIENT_ID`, `wallet-demo` in both stand-in realms, whose client has its own audience mapper) and the credential endpoint `…/v1/certify/issuance/credential`, in the network or on `CERTIFY_PUBLIC_BASE_URL` (the `smoke` client's mapper and, in `hackathon`, both scopes' mappers add `http://certify-nginx/v1/certify/issuance/credential`) |
| The Authorization Server's issuer | `AUTH_SERVER_ISSUER` ([Authorization Server](#authorization-server)) | `http://keycloak:8080/realms/<realm>` | In every access token and Certify's metadata; Certify's issuer URI must equal it |

In a deployment every context URL is `<CERTIFY_PUBLIC_BASE_URL>/contexts/<type>/v1.json`, so Certify's public base URL is the ingress's hostname: the ingress routes `/contexts/` (to `certify-nginx`, which proxies to `vdr`; on transcript-demo, `public-gateway` to `vdr`), and it also forwards Certify's OpenID4VCI paths, so one host serves the credential issuer, the status lists and the contexts. On transcript-demo that is `public-gateway`; on issuer-dev, infra's ingress ([Servers](#servers)). What that host must block is in [Ingress the Issuer needs](#ingress-the-issuer-needs) and the [Ingress allowlist](#ingress-allowlist). `bootstrap.sh` enforces the rule: its validation fails unless every `credential_config` row's `context` is `<base>/contexts/<type>/v<n>.json,https://www.w3.org/ns/credentials/v2` and the issuer metadata lists the same `@context`, the base being taken from `STUDENT_CONTEXT_URL` in `.env` when set, else from `CERTIFY_PUBLIC_BASE_URL` when it is `https`, else the local `http://host.docker.internal:9098`.

Each row carries its context URL twice, and both must name it identically: the `context` column (plain text) and the `@context` array inside the `vc_template` column, which is base64-encoded JSON. At bring-up `bootstrap.sh` moves the `ait-transcript` row to `<base>/contexts/transcript/v1.json` with `vc-stack/context_refresh.sql`, which rewrites both columns, then restarts Certify (and the harness's Mimoto). That script matches only the `ait-transcript` row and the `transcript` path, so the hackathon rows (`developer-passport`, `achievement-certificate`) keep `http://host.docker.internal:9098/contexts/<type>/v1.json`, and a hackathon bring-up with an `https` base fails the validation above. Until a script covers them, a hackathon deployment edits `installations/hackathon/certify_seed.sql` before the database's first start, in each of the two rows: the first URL of the `context` column, and the `vc_template` value, decoded from base64, its `@context` entry for the same URL replaced, and re-encoded as base64 on a single line (Certify's decoder rejects line breaks). On a database already seeded, the same two columns are updated in place, as `context_refresh.sql` does for the AIT row, and Certify is restarted. **Gap, for the owner to close before the hackathon deploy:** no committed step rewrites the hackathon rows; either `context_refresh.sql` is widened to every row and context, or the deployed seed is written with the public URLs.

Every credential's `id` also starts with `mosip.certify.data-provider-plugin.id-field-prefix-uri`, `https://ait.example/credential/` in both installations: embedded, never fetched.

## Ingress allowlist

Every host port of the Compose files, with the deployment that publishes it. Public ports are public for the paths listed only; every other path on them is internal. Services without a host port (`keycloak-server`, `gateway`, `adapter`, `vdr`, `verify-database`, `demo-database`) are internal; `vdr` is reached through the ingress and `certify-nginx`. Certify's management, ledger-search, status and credential-configuration APIs are unauthenticated in stock Certify, so this list is part of what infra deploys. On issuer-dev, infra's ingress takes the place of `public-gateway` (`9098`) and carries the paths of [Ingress the Issuer needs](#ingress-the-issuer-needs).

| Host port | Deployment | Service | Exposure | Public paths |
|---|---|---|---|---|
| `9080` | Demo | `keycloak` | public | The Authorization Server: `/realms/<realm>/` and `/resources/`. Internal: `/admin/` |
| `4100` | Demo | `demo-app` | public | The Portal |
| `4007` | Verify | `verify-ui` | public | The Verify UI |
| `9098` | Demo | `public-gateway` | public | Certify's public base URL on transcript-demo (ask 1). Public: `/contexts/` (the `vdr` container; verifiers fetch it) and Certify's OpenID4VCI endpoints: `/.well-known/openid-credential-issuer`, `/.well-known/did.json`, `/v1/certify/.well-known/`, `/v1/certify/issuance/`, and `GET /v1/certify/credentials/status-list/` (verifiers fetch it). Every other path is blocked. Its `/v1/certify/` route forwards every Certify API to `certify` directly, so the ingress blocks `/v1/certify/ledger-search`, the status API `POST /v1/certify/credentials/status` (revoke), the credential-configuration API and the actuator; `/.well-known/` forwards to `certify-nginx`, so only the two documents above pass; `/v1/verify/` is `verify-service` (internal); `/v1/mimoto/` and, in `ait`, the phone-only locations are the test harness; `/realms/` duplicates `9080` and, if kept, is restricted as there. Its port 8080, Mimoto's config server, has no host port |
| `9091` | Issuer | `certify-nginx` | internal | None directly: wallets and verifiers reach Certify's public paths and the contexts through the ingress, which on issuer-dev sends them all here. The Portal and the harness's Mimoto call it in the network, `bootstrap.sh` and `issuer-smoke.sh` on the host. It forwards every `/v1/certify/` path, so the ingress, not this port, does the blocking |
| `9090` | Issuer | `certify` | internal | None: Certify directly |
| `9095` | Verify | `verify-service` | internal | None: the Verify UI reaches it in the network (VP submission from phones is off) |
| `6440` | Issuer | `database` | internal | None: Postgres |
| `9099` | Demo | `mimoto-service` | internal | None: test harness, not deployed |
| `4004` | Demo | `inji-web` | internal | None: test harness, not deployed |

## Start order and readiness

1. Postgres first, one per deployment that needs one (`database`, `verify-database`, `demo-database`). Their init scripts and the installation's seed run on an empty data directory only, so a changed seed needs a fresh database. Certify needs the Issuer's.
2. Keycloak (`keycloak-server`, then its nginx, in Demo) before Certify validates tokens: Certify fetches the server's keys from `AUTH_SERVER_JWKS_URL`. On issuer-dev, infra's Keycloak is already up.
3. Certify, then `certify-nginx`; the adapter and the Gateway in any order (neither the Gateway nor the plugin calls anything at startup); `vdr` before `public-gateway`. Demo starts after the Issuer and Verify: `public-gateway` depends on `certify-nginx`, `verify-service` and `vdr`, and Mimoto on `certify-nginx` and its config server, `public-gateway`, which starts first because it resolves every upstream per request (step 4).
4. `certify-nginx`, `keycloak` and `public-gateway` name their upstreams through variables with `resolver 127.0.0.11 valid=10s`, so they re-resolve per request (cached ten seconds) and follow a recreated upstream without a restart. `127.0.0.11` is Docker's embedded DNS and exists only under Docker; elsewhere that line names the platform's resolver. What does not re-resolve is restarted by `bootstrap.sh`: `verify-ui`'s stock proxy to `verify-service`, and the harness's Mimoto (it loads Certify's metadata at start) and Inji Web (`vc-stack/nginx.conf` names `mimoto-service` directly). In Mode B, its default and the Keycloak mode this chain runs, it restarts `keycloak`, `certify-nginx`, `mimoto-service`, `inji-web`, `public-gateway` and `verify-ui` after every bring-up; Mode A (`--mode=a`, the eSignet mock) restarts only `mimoto-service`, `inji-web` and `verify-ui`. A deployment without `bootstrap.sh` restarts `verify-ui` after recreating `verify-service`.
5. After a fresh keystore (first start, or a wipe), `bootstrap.sh` reads the live `did:key` from `/.well-known/did.json`, writes it into every `credential_config` row and `CERTIFY_DID` in `vc-stack/.env`, and recreates Certify. The full stack's `bootstrap.sh` run does it; issuer-dev runs `bootstrap.sh --did-refresh` after every `compose up`. With a key held by infra (ask 2), `CERTIFY_DID` is set once.
6. A row changed through template-sync needs nothing restarted. Where Mimoto's metadata cache isn't 0, Mimoto hands out the old metadata until the cache expires. A changed jar needs Certify recreated; a changed realm, `keycloak-server` recreated; a changed `gateway.env`, the Gateway recreated; a changed Authorization Server setting, Certify and `demo-app` recreated and the issuer list rendered again (`run-demo.sh`); a changed adapter CSV, nothing.

## How this page is checked

`vc-stack/test_configuration_contract.py` (host only, no Docker; CI's host-tests job runs it) compares this page with the folder files `vc-stack/compose.yaml` includes (`vc-stack/<folder>/compose.yaml`) in both directions: each check fails on an entry present on one side only, or in the wrong deployment's section.

- Deployments: each folder has exactly one section, which names it in its `**Deploy:**` line and its `compose.yaml`, and has a `**Needs from the other deployments:**` line.
- Services: a section's Services table names the services of its folder, and each Image cell equals the service's `image`, or `built from <Dockerfile path>`.
- Per service: a section's rows (service, Kind, Name, Scope, and Source for a mount) equal its folder's: the name of every `environment` entry; every `env_file` path, and the variable names in it, read from every installation's `gateway.env` and `authorization-server.env` (each must name the same variables in every installation); every volume's container target and its source as a repository path, `<name>` for the installation; and every `ports` entry as written. Scope is derived from the Compose value or source: `installation` when it contains `${INSTALLATION}`, `environment` for any other `${…}`, else `shared`. A variable an env file sets is `environment` when its value there is a `${…}` that `vc-stack/.env` can override, else `installation`, and it must be the same in every installation.
- Compose variables: a section's Variable column equals the `${…}` names its folder's Compose file and env files interpolate.
- [Servers](#servers): each server's Compose file exists, and the folders it includes are the deployments its row names. The two tables name every top-level Compose file of `vc-stack/` and nothing else. Each no-Gateway form includes its stack's folders but `gateway/`, merges `vc-stack/issuer/no-gateway.yaml` over the Issuer's file, and that file sets exactly the environment its row names. Certify passes `MOSIP_CERTIFY_GATEWAY_ENABLED` and `MOSIP_CERTIFY_GATEWAY_URL` through from `vc-stack/.env`, and each installation's properties set the gate on, with the `NO GATEWAY` comment above the URL.
- [Ingress allowlist](#ingress-allowlist): the host ports equal Compose's published host ports, each with its service and the deployment that defines it, and each Exposure is `public` or `internal`.
- Mimoto's config server: both config-server URIs of `mimoto-bootstrap.properties` name a Demo service that mounts the configuration, and the Issuer mounts none of Mimoto's files. No folder but Demo depends on a service outside its own folder.

It does not check values (environment values, Compose defaults, "A deployment sets", the Notes column), command flags such as Keycloak's, mount options, the allowlist's paths or whether a port's exposure is right, any URL (the URL tables, the context URLs, the nginx routes, [Ingress the Issuer needs](#ingress-the-issuer-needs)), the Fixtures to replace tables, the [Per-installation settings](#per-installation-settings), or the start order and scaling text. Last run 2026-11-02: pass. The fixtures, URLs and per-installation settings were checked by hand against `installations/ait/`, `installations/hackathon/` and `vc-stack/config/` on 2026-10-21, and the Issuer's, Demo's and Servers' text against the folder files, `public-gateway-nginx.conf`, `certify-nginx.conf` and `issuer-dev.yaml` on 2026-10-30.
