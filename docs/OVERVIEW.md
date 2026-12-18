---
title: Documentation Index
description: What to read in this repo, in order, and where the rest is.
tags:
  - docs
  - overview
---
# Documentation Index

This repository houses the **Institutional Verifiable Credential Platform (Issuer)**: Inji Certify with its Data-provider plugin, an Adapter behind it, an optional Gateway clearance engine beside it, and a complete demo stack running the issuance journey (sign-in, credential claim into mobile/web wallets, verification, and revocation).

---

## 1. Start here, in this order

1. [README](../README.md): Quick start, architecture, local execution, and testing.
2. [CONTEXT.md](../CONTEXT.md): Common terminology, entities, and invariant rules.
3. [Institutional VC Issuer Proposal](./project/proposal-issuer.md): The architectural foundation of the complete university issuer.
4. [Verifier Scope & Architecture](./project/verifier-scope.md): Verification workflows from paper PDFs to digital OpenID4VP presentations.
5. [Responsibilities](./project/issuer-v0.1/responsibilities.md): Ownership boundaries across the Issuer platform components.
6. [Local stack](./architecture/vc-stack.md): Container services, networking, and deployment topology.
7. [Credential request](./concepts/credential-request.md): Token flow, claims mapping, and Data-provider plugin resolution.
8. [Interface contracts](./project/issuer-v0.1/contracts.md) (with [Adapter OpenAPI](./contracts/adapter-openapi.yaml)): External and internal service boundaries.
9. [Part 2 spec](./project/issuer-v0.1/spec-part-2.md): Planned deliverables for full v0.1.0 close.
10. [Configuration contract](./project/issuer-v0.1/configuration-contract.md): Infrastructure settings and configuration baseline.
11. [CI/CD & Deployment Architecture](./deployment.md): Multi-environment promotion, NetBird VPN mesh, and automated rollback.

---

## 2. Deep Dives & Architectural Decisions

- [ADR 0001: Approval gate sits beside the data path](./adr/0001-approval-gate-beside-the-data-path.md): Why the plugin reads records directly and the Gateway is optional.
- [ADR 0002: VC Lab previews through its own copy of Mimoto's print code](./adr/0002-vc-lab-previews-through-its-own-copy-of-the-print-code.md): Why VC Lab has its own renderer service and never calls the Wallet's `ait-mimoto`.
- [ADR 0003: A Package is Installation-neutral](./adr/0003-a-package-is-installation-neutral.md): Why a Package keeps local addresses and template-sync makes them an Installation's.
- [ADR 0004: The print reads the manifest on the VDR](./adr/0004-the-print-reads-the-manifest.md): Why `ait-mimoto` takes the template and the Background from a version folder's manifest, and fails the print without one.
- [Deviations from the proposal](./project/issuer-v0.1/deviations.md): Documented differences between proposal and current implementation.
- [SIS Adapter handover](./project/issuer-v0.1/sis-adapter-handover.md): Field mapping and expectations for the real SIS Adapter.
- [Transcript JSON-LD context](./concepts/transcript-context.md): Signing rules, `@json` course representations, and context hashing.
- [Transcript credential](./concepts/transcript-credential.md): Schema structure, subject claims, and gotchas.
- [How to add a Verifiable Credential](./guides/how-to-add-vc.md): Step-by-step developer tutorial for adding new credentials to Certify.
- [Credential templates in VC Lab](./guides/vc-lab-templates.md): How a SIS field reaches the printed page (mapping, `#claimValue`), the four files VC Lab takes, and its PDF and quick view.
- [Print from the Wallet on the local stack](./guides/print-from-the-wallet.md): Start `ait-mimoto` beside the local stack, run the print check (course grid from `courses`), swap a template, place a Background, print a VC Lab Package and compare it with VC Lab's preview, and see what running it on dev takes (VC Lab and its renderer included).
- [Search, revoke and restore from the Admin Portal on the local stack](./guides/revoke-from-the-portal.md): Find a transcript's hard copy in the Portal by part of its `tokenSub`, list every issued credential, revoke and restore one, run the revoke check (PASS or FAIL, from the Verifier's answer on the hard copy's QR), and see what running the Portal on dev takes (Certify's internal network, the time zone, the searchable fields read from the ledger, and the read-only database role `certify_reader` with its `CERTIFY_DB_PASSWORD` and its PASS/FAIL role check).
- [VC revocation](./concepts/vc-revocation.md): What a revoke acts on, how it reaches Verifiers (Certify's minute job, 0 to 60 seconds), where the record of issues, revokes and restores lives (the Portal's staff pages read it), and which record (Certify's logs or its two tables) answers which question.
- [Wallet developer URLs](./guides/wallet-developer-urls.md) & [Non-Inji OpenID4VCI wallets](./guides/other-openid4vci-wallets.md): Guidelines for external wallet integration.
- [Schemas](./schemas/): Master JSON schemas and sample credential payloads.

---

## 3. Operational Reference

Lookup guides for operators, developers, and agents:

- [Day-0 Deployment Roadmap & Architecture Strategy](./guides/day-0-deployment.md): Master strategy across the 3 modular deployment stages.
  - [Stage 1: Inji Certify Day-0 Deployment Guide](./guides/day-0-certify.md): Core issuer engine, tenant templates/SQL, SIS adapter connection, and Certify's logs (on a volume for 90 days, how to read them, what they can and can't say, a PASS/FAIL check, and running it on dev).
  - [Stage 2: Inji Web Wallet Day-0 Deployment Guide](./guides/day-0-wallet.md): Holder wallet UI, Keycloak OAuth client configuration, and VCGA catalog.
  - [Stage 3: Inji Verify Day-0 Deployment Guide](./guides/day-0-verify.md): Branded verifier UI, verification rules, and VDR schema trust.
- [CI/CD & Deployment Architecture](./deployment.md): Branch promotions (`dev` -> `uat` -> `main`), secrets, and SSH deployment over NetBird.
- [Main VC issuance path and how it is navigated](./reference/%5BPR-35%5D%20Main%20VC%20issuance%20path%20and%20how%20it%20is%20navigated.html): Where Mimoto reads the issuer list, how one URL in it leads to every address a download uses (each stop with its config files and a real answer from the local stack), and why the wallet shows no issuers today. Made from PR 35's code; GitHub shows it as source, so download it and open it in a browser.
- [VC download troubleshooting](./reference/vc-download-troubleshooting.md): Diagnosing issuer lists, session failures, and token errors.
- [Inji mobile wallet](./reference/inji-mobile-wallet.md): Mobile-specific issuer lists and metadata routing.
- [Pre-authorized flow](./reference/certify-preauth-flow.md): Constraints on multi-mode issuance in Inji Certify 0.14.
- [Issue Tracker Guidelines](./agents/issue-tracker.md): Local Markdown-based ticketing guidelines.

---

## 4. Historical & Stale Content

Historical design and legacy exploratory documents:

- [Approval gate (stale)](./concepts/approval-gate.stale.md): Early exploratory notes prior to ADR 0001.
- Historical commits for retired specifications: Recoverable via `git show 1d68d74:<path>`.
