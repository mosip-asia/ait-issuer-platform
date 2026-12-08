---
title: "Search, revoke and restore from the Admin Portal on the local stack"
description: "Reproduce the Admin Portal's search, revoke and restore from a clean clone, on a hard copy printed through the Wallet's Mimoto, with one PASS/FAIL check against the Verifier, and see what running the Portal on dev takes."
tags:
  - guide
  - portal
  - revocation
---
# Search, revoke and restore from the Admin Portal on the local stack

Registrar staff find the credentials the Issuer platform issued to a student in the Admin Portal, and revoke or restore one. This guide reproduces that on the local stack: it prints a made-up student's transcript through the Wallet's Mimoto, finds it in the Portal by the student's sign-in subject (`tokenSub`), revokes it, and restores it. One command, `scripts/revoke-check.sh`, does the same and asks the Verifier about the hard copy's QR code at each step; it prints `PASS` or `FAIL`. Thas proves it here; Jo runs the Portal on dev from "Running it on dev", below. Thas owns this guide.

Everything here is local, and every student is made up. How a revoke reaches Verifiers, and where the record of issues and revokes lives, is in [VC revocation](../concepts/vc-revocation.md).

## What you need

The same as [Print from the Wallet](./print-from-the-wallet.md#what-you-need): a Linux shell (on Windows, WSL, from a clone in WSL's own home folder), Docker with Compose v2, ports 80 and 8088 free, `*.localhost` resolving to this machine, and the internet. The check also installs a QR reader, `zxing-cpp`, from PyPI into its container at every run.

## 1. Bring the stack up

```bash
git clone https://github.com/mosip-asia/ait-issuer-platform.git ait-transcript
cd ait-transcript
git switch feat/credential-tracking
cp .env.example .env
```

Until this work is merged into `dev`, it is on `feat/credential-tracking`. Once it is merged, make the third line `git switch dev`.

The `.env` lines. Change these three and leave the rest as the example has them:

```
COMPOSE_FILE=compose.yaml:compose.mock.yaml
AUTH_SERVER_ISSUER=http://auth.localhost/realms/ait
AUTH_SERVER_JWKS_URL=http://auth.localhost/realms/ait/protocol/openid-connect/certs
```

`compose.mock.yaml` adds the stand-in Keycloak, the mock Adapter and the Portal, and the two `AUTH_SERVER_*` lines make Certify trust that Keycloak ([Print from the Wallet, section 1](./print-from-the-wallet.md#1-bring-the-stack-up)). Then:

```bash
./scripts/deploy.sh ait --build
./scripts/mimoto-up.sh
```

`deploy.sh` ends with Certify's smoke test. `mimoto-up.sh` starts the Wallet's printer and makes the local Keycloak trust it; it is safe to run again after a failure ([Print from the Wallet, section 2](./print-from-the-wallet.md#2-start-mimoto)).

## 2. Start the Portal

The Portal is the `demo-app` service, behind the Compose profile `portal-gateway`, which `deploy.sh` doesn't start:

```bash
docker compose --profile portal-gateway up -d demo-app
```

It answers at `http://portal.localhost` through Traefik once `curl -s -o /dev/null -w '%{http_code}\n' http://portal.localhost/registrar/login` prints `200`. It joins Certify's network, so it reaches Certify's API at `http://certify-nginx/v1/certify`; `docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' vc-stack-demo-app-1` prints `vc-stack-certify-net vc-stack-mock-net`.

## 3. Search, revoke and restore by hand

Print transcripts first, so the student has credentials: `./scripts/print-check.sh` has Certify issue `st120001`'s transcript through Mimoto four times (one of its prints fails on purpose), each a credential of its own.

1. Open `http://portal.localhost/registrar/login`, pick a registrar persona and press **Continue**. The persona sign-in has no password: the Portal's real sign-in is still to come.
2. Under "Issued credentials", search by `tokenSub` for `st120001`. The search matches the exact value. Each credential configuration Certify publishes gets its own table; the transcript's rows are under "AIT Transcript", one per download, each with its credential ID, when it was issued (in the Installation's time zone, `+07` for `ait`), and its state as Verifiers see it.
3. Press **Revoke** on one row and confirm. The page says the change reaches Verifiers at the next minute mark, 0 to 60 seconds from now. Search again after a minute: the row reads **Revoked**, and its button is **Restore**.
4. Press **Restore** and confirm. After the next minute mark the row reads **Active** again.

## 4. Run the check

```bash
./scripts/revoke-check.sh
```

It prints a line per step and ends with `revoke check: PASS`, then `Hard copy: <folder>`, and the exit status is 0:

```
PASS print: st120001's transcript printed through Mimoto, saved hard-copy.pdf
PASS QR: the hard copy's QR carries credential https://ait.example/credential/<id>
PASS verify: the Verifier reports it valid
PASS search: tokenSub=st120001 shows it, with a Revoke form
PASS revoke: the Portal took the revoke; time to revoked: <n>s (at most 70s)
PASS restore: the Portal took the restore; time to valid: <n>s (at most 90s)
revoke check: PASS
```

A run that ends without `revoke check: PASS` failed: its `FAIL` line names the step (`setup`, `print`, `QR`, `verify`, `search`, `revoke` or `restore`), and the exit status is 1.

What it does, and so proves:

- signs `st120001` in at the local Keycloak and prints the transcript through Mimoto, the way Inji Web does (the print check's own sign-in and download), and keeps the PDF in the folder named on the `Hard copy:` line;
- reads the credential from the PDF's QR code, as a Verifier scanning the paper does, and the Verifier (`http://verifier.localhost/v1/verify`, status checks on) reports it valid;
- signs in to the Portal as the registrar persona and searches `tokenSub=st120001`: the QR's credential ID is a row of the page, with a Revoke form. This proves the Portal's search of the real ledger;
- sends that row's Revoke form, as the browser does once the confirm is accepted, and asks the Verifier every 5 seconds until it reports the hard copy's credential revoked, at most 70 seconds. The Verifier fetches JSON-LD contexts from `w3id.org` at every answer, so an answer that fails meanwhile is asked again, not counted as a failure;
- sends the row's Restore form the same way, until the Verifier reports it valid again, at most 90 seconds.

The wait is Certify's: it publishes revokes and restores from a job that runs every minute at second 0, so one takes 0 to 60 seconds to reach Verifiers, plus the job's own run. The 70 seconds is that minute with room for the run; a restore gets 90, more room, so a slow run doesn't fail the check. The credential the check issued stays in Certify's ledger, valid.

## Stop the stack

```bash
COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(grep ^COMPOSE_FILE= .env | cut -d= -f2-):compose.mimoto.yaml" \
  docker compose --profile portal-gateway down -v --remove-orphans
```

## Running it on dev

What the Portal needs where it is deployed. Each item says how to see it working locally. Today dev doesn't run the Portal: CD runs `scripts/deploy.sh` with dev's own `.env`, and the Portal's service is defined only in `compose.mock.yaml`, behind the `portal-gateway` profile, beside the stand-in Keycloak and mock Adapter that dev must not run. How the Portal is started on dev is Jo's to design. Every setting is in the [configuration contract](../project/issuer-v0.1/configuration-contract.md#demo-app).

### 1. The Portal on Certify's internal network, with the Certify base URL

The Portal reads Certify only through Certify's API, on the internal network: issuer metadata, ledger search, the status lists, and the revoke and restore call. Neither is public, and the Portal never reads Certify's database.

- **What it runs:** the `ait-vc` image (`ghcr.io/mosip-asia/ait-vc:<tag>`, the same image as VC Lab) with `uvicorn portal.main:app --host 0.0.0.0 --port 4100`. The image holds the Portal's code and its fixtures. `compose.mock.yaml` also mounts `./src/portal`, `./scripts`, `./deploy` and `./tests/fixtures` over the image for local development. Don't copy those mounts: dev's checkout is sparse (`deploy/<installation>`, `deploy/base`, `scripts`, `docker` and the root files), so `./src/portal` would be an empty folder hiding the image's code.
- **The network:** it joins Certify's network, which `compose.certify.yaml` names `${COMPOSE_PROJECT_NAME}-certify-net` and where Certify's nginx is `certify-nginx`.
- **The Certify URLs:** `CERTIFY_BASE_URL`, `http://certify-nginx/v1/certify`, and `CERTIFY_DID_URL`, `http://certify-nginx/.well-known/did.json`, where it reads the issuer's `did:key`. Both are in `deploy/<installation>/portal.env`, so dev gets them with its checkout; change them there only where Certify's nginx has another name or path. Neither has a default: the Portal refuses to start without one, naming it.
- **Its env files:** `deploy/<installation>/authorization-server.env` and `deploy/<installation>/portal.env` (this item, 2 and 3), both in dev's checkout.
- **Nothing it keeps lasts:** the request database is a file inside the container (`AIT_DEMO_DB` not set), lost when the container is recreated.
- **Who can reach it:** anyone who reaches the Portal can revoke any issued credential. Its staff page is behind a persona sign-in with no password until the real sign-in comes (issuer-v0.1 ticket 17), and Certify's revoke route has no auth of its own. Keep the Portal off any public address on dev.

Locally: section 2's `docker inspect` names `vc-stack-certify-net`, and the check's `PASS search` line is the Portal's ledger search through `certify-nginx`.

### 2. The time zone: `PORTAL_TIME_ZONE`

Every time the Portal shows is in the Installation's time zone, labelled with the zone's abbreviation. It is an IANA name in `deploy/<installation>/portal.env`: `Asia/Bangkok` for both `ait` and `hackathon`. It has no default: the Portal refuses to start without a valid one, naming `PORTAL_TIME_ZONE`. The file is committed per Installation, so dev gets it with its checkout; change it there, not in `.env`.

Locally: section 3's Issued column reads `+07`.

### 3. The searchable fields: `PORTAL_SEARCHABLE_FIELDS`

The fields staff search by, comma-separated in `deploy/<installation>/portal.env`; the first is the page's default. They equal the names of the Installation's `mosip.certify.indexed-mappings.*` properties in `deploy/<installation>/certify/certify-installation.properties`, since Certify searches only the fields it indexes; `tests/test_installations.py` fails when the two differ. `ait`: `tokenSub,registrationNo,fullName,academicProgram,tokenClientId`. `hackathon`: `tokenSub,teamId,tokenClientId`. No default: the Portal refuses to start without it. Change both files together.

Locally: section 3's "Search by" list, and the check's `PASS search` line by `tokenSub`.

## When something fails

| What you see | Cause |
|---|---|
| `FAIL setup: INSTALLATION is not set in .env` (or `COMPOSE_FILE`) | No `.env` from section 1. |
| `FAIL setup: couldnt install zxing-cpp==... from PyPI` | No network from Docker's containers to PyPI: check it, then run the check again. |
| `FAIL setup: Certify trusts ..., not the local Keycloak: run scripts/mimoto-up.sh` | The two `AUTH_SERVER_*` lines, then `./scripts/mimoto-up.sh`. |
| `FAIL setup: GET http://issuer.localhost/... failed` | Certify is down or still starting: wait until `http://issuer.localhost/.well-known/openid-credential-issuer` answers. |
| `FAIL print: ...` | Mimoto or the print failed: run `./scripts/mimoto-up.sh`, then `./scripts/print-check.sh`, whose failure table in [Print from the Wallet](./print-from-the-wallet.md#when-something-fails) names the cause. |
| `FAIL QR: the hard copy has 0 QR codes, not 1` | The template on the VDR doesn't place `$qrCodeImage`. The committed version folder does: `git checkout -- deploy/ait/vdr/templates/ait-transcript`. |
| `FAIL verify: the Verifier still reports no answer (the Verifier didn't answer ...)` | The Verifier isn't running: `docker compose ps verify verify-ui`. |
| `FAIL verify: the Verifier still reports no answer (the Verifier answered 200: ... LOADING_REMOTE_CONTEXT_FAILED ...)`, or `500` | The Verifier couldn't fetch a JSON-LD context from `w3id.org` for 70 seconds: check the network, then run the check again. |
| `FAIL search: signing in as registrar-001 at http://portal.localhost answered 404 ... Is the Portal up?` | The Portal isn't running: section 2. |
| `FAIL search: tokenSub=st120001 doesn't show ... (HTTP 200: Couldn't reach Certify ...)` | The Portal can't reach `certify-nginx`: it isn't on Certify's network, or Certify is down. |
| `FAIL revoke: the Verifier still reports valid after 70s` (or `restore`, `revoked` after 90s) | Certify's status-list job didn't publish within the minute: check `docker compose logs certify` for the job (it logs status list IDs and counts only), and that `mosip.certify.batch.status-list-update.*` is unset. |
| A printed QR shows Revoked in the Verify UI right after the check | Another run revoked it, or a revoke by hand: Restore it in the Portal. |
