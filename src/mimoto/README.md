# ait-mimoto's three changes to Mimoto

`CredentialPDFGeneratorService.java` is upstream Mimoto's file with three changes. `docker/Dockerfile.mimoto` compiles it against the libraries inside `injistack/mimoto:0.21.0` and puts the class into that image's jar, which gives `ghcr.io/mosip-asia/ait-mimoto`. `scripts/build.sh` builds the image; `compose.mimoto.yaml` runs it locally.

## Upstream

- Repository: <https://github.com/inji/mimoto> (also reachable as `mosip/mimoto`)
- Tag `v0.21.0`, commit `48259310977b06c72401a41b666852362bf20bbc`
- File: `src/main/java/io/mosip/mimoto/service/CredentialPDFGeneratorService.java`

## Licence

Mimoto is licensed under the Mozilla Public License, v. 2.0 (MPL-2.0). This file is a modified copy of an MPL-2.0 file and stays under MPL-2.0. The upstream file carries no licence header of its own; the licence is the upstream repository's `LICENSE`.

> This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. If a copy of the MPL was not distributed with this file, You can obtain one at https://mozilla.org/MPL/2.0/.

## The changes

### 1. `$credentialSubject`

In `generatePdfForVerifiableCredential`, after the template's variables are collected (the `data` map that holds `rowProperties`), one line adds the claims as Mimoto received them:

```java
data.put("credentialSubject", credentialProperties);
```

`credentialProperties` is the map the method already has from `extractCredentialClaims`. A template then reads lists and objects whole, for example `#foreach($term in $credentialSubject.courses)`. `$credentialSubject` is the claims as received, so it skips what `rowProperties` does to them (SD-JWT disclosure masking under `mosip.injiweb.mask.disclosures`, and dropping the face): a template that prints from it decides what shows. `$rowProperties` is unchanged, and so is every other variable but `$backgroundImage` (change 3). Only the Velocity path (v1 data model) changes; the SVG path doesn't use these variables.

### 2. Velocity safety settings

In `renderVCInCredentialTemplate`, the Velocity properties also set `runtime.introspector.uberspect` to `org.apache.velocity.util.introspection.SecureUberspector` and `runtime.references.strict` to `true`. `SecureUberspector` refuses method calls on Java's reflection and system classes, and strict references turn the refusal into an error, so `$credentialSubject.getClass().forName("java.lang.Runtime")` fails the print instead of running. VC Lab's preview runs the same settings (`docs/adr/0002-vc-lab-previews-through-its-own-copy-of-the-print-code.md`). Velocity 1.7 has a known bypass of `SecureUberspector` (CVE-2020-13936); upgrading Velocity is a separate change.

What a template author sees under strict references:

- A reference Velocity can't resolve fails the print: an undefined variable (`$nope`), a property that is missing or null (`$credentialSubject.nmae`, a typo), or a method that isn't there. Upstream Mimoto prints the reference's own text instead. Mimoto answers 500 with `RESIDENT-APP-028`, whose message is Velocity's, naming the reference, its line and its column, and the Wallet gets no PDF.
- `$!x` silences only a null: `$!c.grade` for a course without a grade prints nothing, but `$!nope` for a variable that was never set still fails.
- `#if($x)` is fine on an undefined or null `$x`, and takes the other branch. A comparison is not (`#if($nope == "a")`), nor `#foreach` over an undefined list.
- `#set($v = $rowProperties.get("department"))` for a claim the credential lacks sets `$v` to null (upstream keeps the old value): printing `$v` then fails, so test `#if($v)` first.

### 3. The print reads the manifest

In `renderVCInCredentialTemplate`, the print reads `<credential configuration id>/v1/manifest.json` under Mimoto's template address (`config.server.file.storage.uri`, injected a second time as `vdrBase`; its trailing `/` is required) and takes two things from the manifest's `components` (why: `docs/adr/0004-the-print-reads-the-manifest.md`):

- `template`: the path of the template, relative to the manifest.
- `background`: the path of the Background, relative to the manifest, or `null` for none. `$backgroundImage` becomes its address under `vdrBase`, or null when there is none. The credential file's `display[0].background_image` no longer reaches a template.

Draw the Background with `#if($backgroundImage)<img src="$backgroundImage"/>#end`, which prints nothing when there is none. With no Background, a bare `$backgroundImage` fails the print: 500, `RESIDENT-APP-028`, `Reference $backgroundImage evaluated to null when attempting to render at Credential Template[line 1, column 23]` (measured on the running `ait-mimoto`). So does one inside `#if($backgroundImage != "")` alone, as null passes that test.

The version `v1` is one hard-coded line. Mimoto fetches the manifest and the template at every print and caches neither, so a file replaced on the VDR prints at the next print. Upstream's lookup, kept as a comment beside the new one, isn't called: neither the fixed name `<issuer id>-<credential configuration id>-template.html` nor the fallback template is read, and the issuer id isn't part of the path.

Mimoto checks nothing in the manifest; VC Lab does, when it writes one. A missing manifest, template or `background` key, or a web page in the manifest's place, fails the print with an error and no PDF. The paths go to `getJson` with `null`, not `""`: with `""`, a path that is no legal address (one with a space) comes back as an empty string, which prints a blank page with no error; with `null` the print fails. A Background that can't be fetched prints without it.

A comment beginning `// ait-mimoto` marks each changed place. To see the whole change against upstream:

```bash
git clone --depth 1 --branch v0.21.0 https://github.com/inji/mimoto.git /tmp/mimoto
diff /tmp/mimoto/src/main/java/io/mosip/mimoto/service/CredentialPDFGeneratorService.java src/mimoto/CredentialPDFGeneratorService.java
```
