---
title: VC Revocation
description: What a revoke acts on, how it reaches Verifiers (Certify's minute job, 0 to 60 seconds), where the record of issues, revokes and restores lives, and which record (Certify's logs or its two tables) answers which question.
type: concept
tags:
  - wiki
  - concept
  - credential
  - revocation
  - certify
---
# VC Revocation

Revocation acts on one [issued credential](../../CONTEXT.md): one credential Certify signed. Every Wallet download is a new one, with its own credential ID and its own place on a status list. The [hard copy](../../CONTEXT.md) a Wallet prints carries that same credential in its QR code, so revoking the credential revokes the Wallet's copy and every hard copy printed from it. The student's other issued credentials stay valid. Facts below were checked in Inji Certify v0.14.0's source and on the local stack on 2026-12-02 and 2026-12-03.

## Revoke and restore from the Admin Portal

The Portal's staff pages read Certify's `ledger` table ([The record](#the-record)) directly, as the read-only database role `certify_reader`, which reads six of its columns and nothing else in Certify's database ([configuration contract](../project/issuer-v0.1/configuration-contract.md#the-portals-database-role)):

- **The staff search** looks in one credential configuration at a time: staff pick one of the configurations Certify publishes, then one of the indexed keys that configuration's rows carry in the ledger, and it finds the rows whose value for it contains the typed value, in any case, newest first, 100 to a page, in one table with those keys as columns. No setting lists the fields: Certify writes only the values its `mosip.certify.indexed-mappings.*` properties pick (`deploy/<installation>/certify/certify-installation.properties`), so no other field of a credential is in the ledger.
- **The "All credentials" page** lists every row of every configuration in one table, newest first, 100 to a page, with its configuration, credential ID, issue time, state and every indexed key the ledger holds. Its search, by credential ID or by one of those keys, covers the whole table. A row whose type matches no configuration Certify publishes shows as "Unknown configuration", with its type.

Each row's state is read from the public status list as Verifiers see it: active, revoked, or not revocable (the credential has no status entry). Staff revoke a row of the search, or restore a revoked one, each behind a confirmation. The Portal sends Certify's status call, `POST /v1/certify/credentials/status` with the row's credential ID and status `true` (revoke) or `false` (restore), and then says the change reaches Verifiers at the next minute mark, 0 to 60 seconds later. The Portal keeps no state of its own about the change. Everything else it reads from Certify goes through Certify's API: the issuer metadata, the status lists, and the student side, which still finds a degree's transcripts through Certify's ledger-search API.

Reissuing isn't the Portal's job: a student gets a new issued credential by downloading again.

## When Verifiers see it

A revoke or restore is recorded at once: Certify's status call inserts one row into `credential_status_transaction` and answers. Verifiers read the signed status list, and Certify rewrites that list only in a scheduled job, `StatusListUpdateBatchJob`. The job runs on the Spring cron `mosip.certify.batch.status-list-update.cron-expression`, default `0 0/1 * * * *`: every minute at second 0. A change therefore reaches Verifiers when the job next runs, 0 to 60 seconds after it was sent, depending on where in the minute it landed. It is not a fixed delay. On the local stack one revoke reached the Verifier after 10 seconds and the next after 40.

A faster schedule alone doesn't speed it up. The job runs under a ShedLock lock that Certify holds for at least `mosip.certify.batch.status-list-update.lock-at-least-for`, default `50s`, from the start of each run, however short the run. A run scheduled while the lock is held is skipped. Shortening the delay needs both settings changed. No Installation sets either today; the [configuration contract](../project/issuer-v0.1/configuration-contract.md#status-list-job) lists them.

## The record

The full record of what was issued, revoked and restored is Certify's own two tables, in its database's `certify` schema. Certify's application log and its access log answer part of it, and are kept for 90 days on a volume ([Certify's logs](../guides/day-0-certify.md#7-certifys-logs)). The Portal keeps no log.

| Table | One row per | Holds |
|---|---|---|
| `ledger` | issue | The credential ID, the issuer, the type string (for the transcript `AitTranscriptCredential,VerifiableCredential`), the issue time (`issuance_date`, UTC stored without a zone), the indexed values (`indexed_attributes`) and the status-list entry |
| `credential_status_transaction` | revoke or restore | The credential ID, `status_value` (`true` revoke, `false` restore), the status list and index, when it was sent (`cr_dtimes`), and whether the job has published it (`is_processed`, `processed_dtimes`) |

Certify writes a credential's ledger row, and its log lines at issue, just before it signs the credential (`CertifyIssuanceServiceImpl` in v0.14.0 stores the row, then adds the proof), so a failed signing or a failed print still leaves them: they record an issue attempted. The Portal can't tell those rows from credentials a Wallet holds: its staff pages show them all. A credential the Wallet received is one whose ledger row exists and whose request didn't end in an error.

Which record answers which question:

| Question | Record | What it can't say |
|---|---|---|
| Who was issued a credential, and when | The application log at issue: one `LedgerUtils` line per indexed value, in plain text (`tokenSub`, `registrationNo`, `fullName`, `academicProgram` and `tokenClientId` for `ait`; `tokenSub`, `teamId` and `tokenClientId` for `hackathon`), and `Successfully claimed index <i> for status list: <list>`. The status list and index are unique per credential and lead to its ledger row, which holds the credential ID | The credential ID itself, and whether the signing succeeded |
| When a status call was made | The access log: a `POST /v1/certify/credentials/status` line per call, with its time and HTTP code | Which credential, whether it was a revoke or a restore, and whether Certify accepted it: Certify answers HTTP 200 to most failed calls too. The application log writes nothing for a status call |
| What happened to one credential | Both tables, by its credential ID | Who revoked |
| Who revoked or restored | Nothing names the staff member: Certify's status call takes no user. This waits for the Portal's sign-in (issuer-v0.1 ticket 17) | |

The status-list job logs only status-list IDs and counts. Both logs stamp times in UTC; the Portal shows times in the Installation's time zone.

## What revocation doesn't do

Revocation acts on credentials already issued. Stopping future issues is the SIS Adapter's: it stops serving the student's record. The Issuer platform keeps no blocked list. A student whose record was corrected in SIS downloads again and gets a new issued credential.

## Gotchas

- **Only a Data Model 2.0 request gets a status entry.** Certify adds `credentialStatus` only when the credential configuration has a status purpose and the request's `@context` contains `https://www.w3.org/ns/credentials/v2`. A credential issued without it can't be revoked, and the Portal marks it not revocable.
- **The template builds `credentialStatus` field by field** (`"id": "${credentialStatus.id}"`, and so on, in `deploy/<name>/certify/credentials/*.json`). A bare `${credentialStatus}` renders a Java map (`{type=BitstringStatusListEntry, ...}`), not JSON, and Certify fails with `org.json.JSONException`.
- **Ledger search answers 204 with an empty body** when nothing matches, not `200 []`. `src/portal/certify_client.py` checks for content before parsing.
- **A status entry in the ledger isn't proof of revocation.** The proof is the bit in the signed status list: fetch `GET /v1/certify/credentials/status-list/<id>`, decode `credentialSubject.encodedList` (multibase `u`, base64url, then gzip) and read the bit at the index, most significant bit first in each byte ([Bitstring Status List](https://www.w3.org/TR/vc-bitstring-status-list/)). `src/portal/certify_client.py` reads states this way.

## Related

- [Print from the Wallet](../guides/print-from-the-wallet.md): the hard copy and its QR on the local stack
- [Search, revoke and restore from the Admin Portal](../guides/revoke-from-the-portal.md): the revoke and restore on the local stack, checked against the Verifier
- [Transcript credential design](./transcript-credential.md): the template the status entry lives in
- [Certify's logs](../guides/day-0-certify.md#7-certifys-logs): where the application log and the access log are, how to read them, and their check
- [Configuration contract](../project/issuer-v0.1/configuration-contract.md): the job's settings, the logs' and the Portal's
