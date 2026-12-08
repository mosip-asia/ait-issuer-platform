# AIT Issuer platform

The Issuer platform, the product that AIT's transcript service and the sandbox hackathon each deploy as an Installation. Terms agreed on 2026-10-19; Hard copy, Pilot and Adapter added 2026-10-20; Issuer and Issuer platform told apart on 2026-10-30; Data-provider plugin added, and the Gateway made optional, on 2026-11-02 ([ADR 0001](docs/adr/0001-approval-gate-beside-the-data-path.md)); Issued credential added, and Hard copy rewritten as the Wallet's PDF, on 2026-12-03.

## Language

**Issuer platform**:
The product Thas's team owns: one codebase of the Issuer, the Verifier, the Admin Portal and VC Lab that turns an organisation's records into verifiable credentials, configured per Installation.
_Avoid_: Issuer (when the whole product is meant), Issuer product, issuing engine, institutional issuer, Certify (when the whole product is meant)

**Issuer**:
The deployment that `vc-stack/issuer/` brings up: the Issuer's Postgres (holding Certify's schema), Certify, certify-nginx, and the mock VDR, which serves the Issuer's JSON-LD contexts until Jo's VDR does (Certify needs them to sign). Certify's one data provider is the Data-provider plugin, set by `mosip.certify.integration.data-provider-plugin` in each Installation's properties; the Certify image bundles other providers, so the smokes pin the plugin's keys and its log line. With the Gateway enabled, nothing the Adapter serves skips the Checklist; without it, the Issuer issues every record the Adapter serves to whoever may sign in at the Authorization Server.
_Avoid_: the product (that is the Issuer platform), Certify (when the whole deployment is meant)

**Installation**:
One deployment of the Issuer platform for one organisation, such as AIT or the hackathon; it contains an Issuer. Installations differ only in configuration.
_Avoid_: project (when the deployment is meant), profile, tenant

**Certify**:
Inji Certify, the signing engine inside the Issuer. It signs credentials and keeps the ledger and the status lists.
_Avoid_: issuer (when the engine is meant), signing service

**Data-provider plugin**:
The Issuer's piece inside Certify that obtains a credential's record from the Adapter, after the Gateway approves it when the Installation runs one.
_Avoid_: Gateway plugin, Gateway (when the plugin is meant), connector

**Gateway**:
The Issuer's optional Approval gate, which evaluates the Checklist when a credential is requested. An Installation may run without it.
_Avoid_: middleware, policy engine, adapter (when the gateway is meant), data-provider plugin

**Checklist**:
The ordered list of checks an organisation sets per credential type, evaluated when a credential is requested, that decides whether it may be issued.
_Avoid_: workflow, approval process, approval queue, prerequisite checklist, Function 1

**Check**:
One entry in a checklist. Its kind says what evidence it needs: a predicate over the record, or a required presentation.
_Avoid_: rule, step, policy

**Approval gate**:
The point in the issuance protocol where a failed checklist stops the credential from being released: the Gateway's `POST /evaluations`, which the Data-provider plugin asks before it fetches the record.
_Avoid_: UI-gated approval, approval enforcement

**Admin Portal**:
The Issuer platform's web application for the organisation's staff: review, search, revoke and print.
_Avoid_: registrar portal, demo-app, OSA console, management portal, Function 2

**Verifier**:
The stock Inji Verify deployed with the Issuer platform as the reference way to check its credentials. Any standards-conformant verifier may stand in for it.
_Avoid_: web verifier, universal verifier, Cloud Run verifier

**VC Lab**:
The Issuer platform's template workshop: it previews a credential's template, credential file and Background as a Wallet prints them, and exports them as a Package. It publishes nothing: an organisation places the Package by hand.
_Avoid_: Card Display Lab, presentation template designer

**Adapter**:
The read-only service that serves an organisation's records to the Data-provider plugin and their eligibility attributes to the Gateway under the adapter contract; one per installation. The CSV-backed mock stands in until the organisation's own adapter exists.
_Avoid_: data source, SIS integration (that is what the real adapter wraps), plugin (that is the Data-provider plugin)

**VDR**:
The public host, owned by Track 3, for the DID document, status lists and JSON-LD contexts that verifiers fetch, and for the templates and Backgrounds that Wallets and the Portal fetch to print a credential. Verifiers never use its templates.
_Avoid_: public registry, registry host, CDN, trust registry (that is the trusted-issuer list, a different thing)

**Wallet**:
Any OpenID4VCI-conformant holder application. The Issuer platform promises a valid credential offer and nothing about the wallet; Inji Web is used only to test issuance.
_Avoid_: web wallet (as a deliverable), student catalog, walletless mode

**Issued credential**:
One credential Certify signed. Every Wallet download is a new one, with its own ID and its own place on the revocation list. Revocation acts on one issued credential.
_Avoid_: copy, download, VC (when one signed credential is meant)

**Hard copy**:
The PDF a Wallet prints through the Issuer platform's Mimoto, from the VC Lab template, carrying the issued credential in its QR code and verifiable by the Verifier. Revoking the credential revokes its hard copies.
_Avoid_: walletless PDF, printed credential, paper transcript (when the PDF is meant)

**Credential configuration id**:
The name an Issuer gives one kind of credential it issues, such as `ait-transcript`. It is the `credential_config_key_id` of its credential file, and the folder its template and Background are placed under on the VDR.
_Avoid_: credential type (when the id is meant; the type is what the credential says it is, such as `AitTranscriptCredential`, and is what a Checklist is set for), scope

**Background**:
The picture of an organisation's pre-printed paper (watermark, seal, signature) that a printout lays under the template. The Issuer platform ships none: an organisation that wants one publishes it on its own VDR, which makes it public, and that choice is the organisation's.
_Avoid_: watermark (only one part of it), letterhead, template (the template is the layout drawn over it)

**Package**:
The files VC Lab exports for one credential configuration id (the manifest, which says where the template and the Background are; the template; the Background, if there is one; the credential file; and a sample record that is not deployed), laid out as they go onto the VDR and into Certify. An organisation places them by hand. VC Lab reads a Package back.
_Avoid_: download, bundle, zip, set (the set is what VC Lab holds while you edit)

**Pilot**:
The first issuance to real people: a small group of students chosen by the registrar's office, given a wallet claim and a hard copy from real records. Pilot credentials carry no compatibility promise and may be revoked.
_Avoid_: mid-December issuance, POC, UAT (that is an environment, not the pilot)
