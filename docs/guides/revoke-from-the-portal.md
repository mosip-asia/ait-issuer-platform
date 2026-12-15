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

The same as [Print from the Wallet](./print-from-the-wallet.md#what-you-need): a Linux shell (on Windows, WSL, from a clone in WSL's own home folder), Docker with Compose 2.1 or newer (`deploy.sh` waits with `docker compose up --wait`), ports 80 and 8088 free, `*.localhost` resolving to this machine, and the internet. The check also installs a QR reader, `zxing-cpp`, from PyPI into its container at every run.

## 1. Bring the stack up

```bash
git clone https://github.com/mosip-asia/ait-issuer-platform.git ait-transcript
cd ait-transcript
git switch feat/credential-listing
cp .env.example .env
```

Until this work is merged into `dev`, it is on `feat/credential-listing`. Once it is merged, make the third line `git switch dev`.

The `.env` lines. Change these three and leave the rest as the example has them:

```
COMPOSE_FILE=compose.yaml:compose.mock.yaml
AUTH_SERVER_ISSUER=http://auth.localhost/realms/ait
AUTH_SERVER_JWKS_URL=http://auth.localhost/realms/ait/protocol/openid-connect/certs
```

`compose.mock.yaml` adds the stand-in Keycloak, the mock Adapter and the Portal, and the two `AUTH_SERVER_*` lines make Certify trust that Keycloak ([Print from the Wallet, section 1](./print-from-the-wallet.md#1-bring-the-stack-up)). The example's `CERTIFY_DB_PASSWORD=certify_reader_local` is the password of the Portal's database role; keep it locally ("Running it on dev", item 4). Then:

```bash
./scripts/deploy.sh ait --build
./scripts/mimoto-up.sh
```

`deploy.sh` creates the Portal's database role on the way (its log says `certify_reader is up to date.`) and ends with Certify's smoke test. `mimoto-up.sh` starts the Wallet's printer and makes the local Keycloak trust it; it is safe to run again after a failure ([Print from the Wallet, section 2](./print-from-the-wallet.md#2-start-mimoto)).

## 2. Start the Portal

The Portal is the `demo-app` service, behind the Compose profile `portal-gateway`, which `deploy.sh` doesn't start:

```bash
docker compose --profile portal-gateway up -d demo-app
```

It answers at `http://portal.localhost` through Traefik once `curl -s -o /dev/null -w '%{http_code}\n' http://portal.localhost/registrar/login` prints `200`. It joins Certify's network, so it reaches Certify's API at `http://certify-nginx/v1/certify` and Certify's database at `database:5432`; `docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' vc-stack-demo-app-1` prints `vc-stack-certify-net vc-stack-mock-net`.

## 3. Search, revoke and restore by hand

Print transcripts first, so the student has credentials: `./scripts/print-check.sh` has Certify issue `st120001`'s transcript through Mimoto four times (one of its prints fails on purpose), each a credential of its own.

1. Open `http://portal.localhost/registrar/login`, pick a registrar persona and press **Continue**. The persona sign-in has no password: the Portal's real sign-in is still to come.
2. Under "Issued credentials", pick the configuration **AIT Transcript**: the "Search by" list then offers the indexed keys its credentials carry in the ledger. Search by `tokenSub` for `st120001`. The search finds the value anywhere in the field, in any case (`T120001` finds it too), newest first, 100 rows to a page, in one table, "AIT Transcript": one row per download, each with its credential ID, when it was issued (in the Installation's time zone, `+07` for `ait`), its state as Verifiers see it, and the values Certify indexed for it.
3. **All credentials**, at the top of the page, lists every issued credential of every configuration, newest first, with every indexed key the ledger holds as a column. Its search, by `credential_id` or by one of those keys, covers the whole list.
4. Back on **Requests and search**, press **Revoke** on one row of the search and confirm. The page says the change reaches Verifiers at the next minute mark, 0 to 60 seconds from now. Search again after a minute: the row reads **Revoked**, and its button is **Restore**.
5. Press **Restore** and confirm. After the next minute mark the row reads **Active** again.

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
- signs in to the Portal as the registrar persona and searches `tokenSub=st120001`: the QR's credential ID is a row of the page, with a Revoke form. This proves the Portal's search of Certify's ledger table, read as `certify_reader`;
- sends that row's Revoke form, as the browser does once the confirm is accepted, and asks the Verifier every 5 seconds until it reports the hard copy's credential revoked, at most 70 seconds. The Verifier fetches JSON-LD contexts from `w3id.org` at every answer, so an answer that fails meanwhile is asked again, not counted as a failure;
- sends the row's Restore form the same way, until the Verifier reports it valid again, at most 90 seconds.

The wait is Certify's: it publishes revokes and restores from a job that runs every minute at second 0, so one takes 0 to 60 seconds to reach Verifiers, plus the job's own run. The 70 seconds is that minute with room for the run; a restore gets 90, more room, so a slow run doesn't fail the check. The credential the check issued stays in Certify's ledger, valid.

## Stop the stack

```bash
COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(grep ^COMPOSE_FILE= .env | cut -d= -f2-):compose.mimoto.yaml" \
  docker compose --profile portal-gateway down -v --remove-orphans
```

## Running it on dev

What the Portal needs where it is deployed. Each item says how to see it working locally. On a server `compose.portal.yaml` runs it: the published image on Certify's network, its request database on a volume, and Traefik asking for one shared password before any page opens. Only that password lets it have a public address before the real sign-in (item 1, "Who can reach it"). The file's header lists what it needs in `.env`. The local service, `demo-app` in `compose.mock.yaml`, sits behind the `portal-gateway` profile beside the stand-in Keycloak and mock Adapter, which no server runs. Every setting is in the [configuration contract](../project/issuer-v0.1/configuration-contract.md#demo-app).

### 1. The Portal on Certify's internal network, with the Certify base URL

The Portal reaches Certify on Certify's internal network in two ways. Through Certify's API: the issuer metadata, the status lists, the revoke and restore call, and the student side's ledger search. Through Certify's database: the staff pages read the ledger table as the read-only role `certify_reader` (item 4). Neither is public.

- **What it runs:** the `ait-vc` image (`ghcr.io/mosip-asia/ait-vc:<tag>`, the same image as VC Lab) with `uvicorn portal.main:app --host 0.0.0.0 --port 4100`. The image holds the Portal's code and its fixtures. `compose.mock.yaml` also mounts `./src/portal`, `./scripts`, `./deploy` and `./tests/fixtures` over the image for local development. Don't copy those mounts: dev's checkout is sparse (`deploy/<installation>`, `deploy/base`, `scripts`, `docker` and the root files), so `./src/portal` would be an empty folder hiding the image's code.
- **The network:** it joins Certify's network, which `compose.certify.yaml` names `${COMPOSE_PROJECT_NAME}-certify-net` and where Certify's nginx is `certify-nginx` and its database is `database` (item 4).
- **The Certify URLs:** `CERTIFY_BASE_URL`, `http://certify-nginx/v1/certify`, and `CERTIFY_DID_URL`, `http://certify-nginx/.well-known/did.json`, where it reads the issuer's `did:key`. Both are in `deploy/<installation>/portal.env`, so dev gets them with its checkout; change them there only where Certify's nginx has another name or path. Neither has a default: the Portal refuses to start without one, naming it.
- **Its env files:** `deploy/<installation>/authorization-server.env` and `deploy/<installation>/portal.env` (this item, 2, 3 and 4), both in dev's checkout.
- **Nothing it keeps lasts:** the request database is a file inside the container (`AIT_DEMO_DB` not set), lost when the container is recreated.
- **Who can reach it:** anyone who reaches the Portal can revoke any issued credential. Its staff page is behind a persona sign-in with no password until the real sign-in comes (issuer-v0.1 ticket 17), and Certify's revoke route has no auth of its own. Keep the Portal off any public address on dev.

Locally: section 2's `docker inspect` names `vc-stack-certify-net`, and the check's `PASS revoke` and `PASS restore` lines are the Portal's status calls through `certify-nginx`.

### 2. The time zone: `PORTAL_TIME_ZONE`

Every time the Portal shows is in the Installation's time zone, labelled with the zone's abbreviation. It is an IANA name in `deploy/<installation>/portal.env`: `Asia/Bangkok` for both `ait` and `hackathon`. It has no default: the Portal refuses to start without a valid one, naming `PORTAL_TIME_ZONE`. The file is committed per Installation, so dev gets it with its checkout; change it there, not in `.env`.

Locally: section 3's Issued column reads `+07`.

### 3. The searchable fields come from the ledger

No setting: the fields staff search by are the indexed keys the ledger's rows carry, read when the page loads, per configuration on the search and across every configuration on **All credentials**. Certify writes only the values its `mosip.certify.indexed-mappings.*` properties pick (`deploy/<installation>/certify/certify-installation.properties`), so no other field of a credential is in the ledger. `ait` indexes `tokenSub`, `registrationNo`, `fullName`, `academicProgram` and `tokenClientId`; `hackathon` indexes `tokenSub`, `teamId` and `tokenClientId`.

To make another field searchable, add a `mosip.certify.indexed-mappings.<key>` line to the Installation's Certify settings and redeploy Certify. It covers credentials issued after that only, and it puts one more student value in the ledger and in Certify's log, which writes every indexed value at INFO. A configuration with no credentials issued yet has no field to search, and the page says so.

Locally: section 3's "Search by" lists, and the check's `PASS search` line by `tokenSub`.

### 4. The ledger table, read as `certify_reader`: `CERTIFY_DB_PASSWORD`

The staff search and the "All credentials" page read Certify's `certify.ledger` table directly, as the read-only database role `certify_reader`. The role reads six columns of that table and nothing else in `inji_certify`; its grants, the deploy step and how to undo it are in the [configuration contract](../project/issuer-v0.1/configuration-contract.md#the-portals-database-role).

- **The password, in dev's `.env`:** add `CERTIFY_DB_PASSWORD=<a password of your own>` to dev's `.env` before this change reaches dev; `.env.example`'s `certify_reader_local` is for local stacks. Until it is there, CD's `scripts/deploy.sh` stops at its first step, `scripts/check-env.sh`, with `Missing 1 configuration key(s) in '.env'` and `✗ CERTIFY_DB_PASSWORD`, before it touches any container, and CD rolls dev back to its last verified deployment. Compose passes the value from `.env` to two containers: `database` (`compose.database.yaml`), where `deploy.sh` sets it on the role, and the Portal (`compose.mock.yaml`'s `demo-app`, the way `POSTGRES_PASSWORD` reaches `database`). However the Portal is started on dev, its container gets `CERTIFY_DB_PASSWORD` from the same `.env`. Without it the Portal stops at start; its log says `RuntimeError: CERTIFY_DB_PASSWORD is not set: set it in .env, which Compose passes to the Portal`.
- **The Portal reaching `database:5432`:** `CERTIFY_DB_HOST=database`, `CERTIFY_DB_NAME=inji_certify` and `CERTIFY_DB_USER=certify_reader` are in `deploy/<installation>/portal.env`, in dev's checkout. `database` is the Postgres container's name on Certify's network (`compose.database.yaml` gives it that alias), the network item 1 puts the Portal on; 5432 is Postgres's own port inside that network, so no host port is involved. Without one of the three, the Portal stops at start, naming it.
- **`deploy.sh` creates the role:** on every run, after it starts the services, it waits for `database` to be healthy and runs `deploy/base/certify_reader.sql` in that container; its log says `certify_reader is up to date.` On dev's existing database the first run creates the role, and every later run sets the password and grants again, with no `--wipe`. Changing the password is: change it in `.env`, run `deploy.sh`, then recreate the Portal's container so it gets the new value. The wait is `docker compose up -d --wait database`, which needs Compose 2.1 or newer: `docker compose version` on dev says which it has.
- **The check, PASS or FAIL:** on dev's host, from the checkout, after a deploy:

  ```bash
  ./scripts/reader-role-check.sh
  ```

  It connects as `certify_reader` with the password the `database` container got, by the name `database` as the Portal does, and prints six lines and a result. It exits 0 on PASS and 1 on FAIL:

  ```
  PASS current_user is certify_reader
  PASS SELECT of the granted ledger columns works
  PASS SELECT of certify.credential_config is refused
  PASS INSERT into certify.ledger is refused
  PASS CREATE TEMP TABLE is refused
  PASS a wrong password is refused
  RESULT PASS
  ```

  A `FAIL` line names what went wrong; [When something fails](#when-something-fails) has the common ones.
- **Who can reach it:** the "All credentials" page lists every issued credential with every indexed value the ledger holds, for `ait` each student's `tokenSub`, `registrationNo`, `fullName`, `academicProgram` and `tokenClientId`, to anyone who picks a registrar persona, which needs no password. Thas accepts this only with the Portal kept off any public address until the real sign-in (issuer-v0.1 ticket 17). Keep it off one on dev.

Locally, on a database from before this change, as dev's is: deploy `feat/credential-tracking` with section 1, then switch to this branch and run `./scripts/deploy.sh ait --build` again without `--wipe`. With the old `.env` it stops at `check-env.sh`, naming `CERTIFY_DB_PASSWORD`; add the line from `.env.example` and run it again. Then section 2's start command, `./scripts/reader-role-check.sh` prints `RESULT PASS`, and **All credentials** reads "No credential has been issued yet" until section 3 prints some.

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
| `deploy.sh` stops with `Missing 1 configuration key(s) in '.env'` and `✗ CERTIFY_DB_PASSWORD` (or `CERTIFY_DB_PASSWORD is empty`) | `.env` has no password for the Portal's database role: add `CERTIFY_DB_PASSWORD` ("Running it on dev", item 4). |
| The Portal's container exits; `docker compose logs demo-app` says `RuntimeError: CERTIFY_DB_PASSWORD is not set` (or `CERTIFY_DB_HOST`, `CERTIFY_DB_NAME`, `CERTIFY_DB_USER`) | The Portal didn't get that setting: the password from `.env`, the other three from `portal.env` (item 4). |
| `FAIL search: ... (HTTP 200: The credential list can't be read right now ...)`, or the same on **All credentials**, and `docker compose logs demo-app` says `The ledger table can't be read: ... password authentication failed for user "certify_reader"` | The Portal's `CERTIFY_DB_PASSWORD` isn't the one `deploy.sh` last set on the role: the password changed in `.env` without a deploy, or the Portal wasn't recreated after one. Run `./scripts/deploy.sh ait`, then section 2's start command. |
| `FAIL current_user is certify_reader: ... password authentication failed for user "certify_reader"`, every line `FAIL` | The role doesn't exist, or doesn't have the password `.env` now holds: `deploy.sh` hasn't run since the password changed. Run `./scripts/deploy.sh ait` and the check again. |
| Any other `FAIL` line of `reader-role-check.sh` | The role has a right it shouldn't, or lacks one. `./scripts/deploy.sh ait` sets the grants of `deploy/base/certify_reader.sql` again and takes back any other right on `certify.ledger` and `TEMP`; a right on another table that someone gave by hand needs a `REVOKE ... FROM certify_reader` by hand. |
| `FAIL revoke: the Verifier still reports valid after 70s` (or `restore`, `revoked` after 90s) | Certify's status-list job didn't publish within the minute: check `docker compose logs certify` for the job (it logs status list IDs and counts only), and that `mosip.certify.batch.status-list-update.*` is unset. |
| A printed QR shows Revoked in the Verify UI right after the check | Another run revoked it, or a revoke by hand: Restore it in the Portal. |
