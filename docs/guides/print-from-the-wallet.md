---
title: "Print from the Wallet on the local stack"
description: "Reproduce the Wallet's PDF from a clean clone: start ait-mimoto beside the local stack, run the print check, swap a template, place a Background, print a VC Lab Package and compare it with VC Lab's preview, and see what running it on dev takes."
tags:
  - guide
  - wallet
  - mimoto
  - print
---
# Print from the Wallet on the local stack

The Wallet's PDF is made by Mimoto, not by Certify. This guide starts `ait-mimoto` (Mimoto 0.21 with three changes, below) beside the local stack, prints a made-up student's transcript through it, and checks the PDF, course grid included. Section 6 then prints a Package from VC Lab and compares it with VC Lab's preview. Thas proves it here; Jo runs it on dev from "Running it on dev", below. Thas owns this guide; Thas's team keeps it working.

Everything here is local. The Mimoto overlay (`compose.mimoto.yaml`) is never used by CD or any deployment, and all data is made up.

## What `ait-mimoto` is

`ait-mimoto` is upstream `injistack/mimoto:0.21.0` with three changes (`src/mimoto/README.md`):

1. **The template gets the claims as Mimoto received them, as `$credentialSubject`.** Upstream turns every claim into one string before the template sees it, and every list of objects becomes `""`, so a template can't loop over `courses`.
2. **The print runs Velocity with `SecureUberspector` and strict references.** A template that reaches for Java internals (for example `$x.getClass().forName("java.lang.Runtime")`) fails to print instead of running it, and so does a template with a reference Velocity can't resolve, such as a typo. VC Lab previews with the same settings (ADR 0002).
3. **The print reads the manifest** (ADR 0004). Each credential configuration id has a version folder on the VDR, `<credential configuration id>/v1/`. Mimoto reads `manifest.json` there at every print and follows it to the one template and the one Background, or none. `$backgroundImage` comes only from the manifest. The credential file's `display[0].background_image` is the wallet's card picture and no longer reaches a template. A credential configuration without a version folder fails to print: nothing prints in its place.

`$rowProperties` and the other variables are as upstream has them. Change 1 lets a template loop over `courses`; it doesn't change what any template prints by itself. The grid prints only once the template on the VDR uses the convention in "Template conventions". The committed version folder (`deploy/ait/vdr/templates/ait-transcript/v1/`) has a template with no `$credentialSubject` branch, which prints `courseList`, and a manifest whose Background is `null`. The print check swaps in its own, and puts the committed ones back.

## What you need

- A Linux shell with these tools on its `PATH`: `bash`, `docker` (with Compose v2 and, if Docker's config names one, its credential helper), `git`, `curl`, `jq`, `openssl`, `python3` (3.8 or later; standard library only), `awk` and the usual coreutils (`sed`, `grep`, `tr`, `cut`, `base64`, `mktemp`, `id`, `wc`, `seq`, `timeout`, `cp`, `chmod`). `jq` is the one most boxes lack: `scripts/deploy.sh` runs a smoke test that exits without it. On Windows, run everything in WSL, from a clone inside WSL's own home folder (bind mounts fail from `/mnt/c`).
- Ports 80 and 8088 free (Traefik publishes 80 and its dashboard on `TRAEFIK_DASHBOARD_PORT`, 8088 in `.env.example`), and `*.localhost` names resolving to this machine (Linux and recent Windows do this).
- The internet. Certify and Mimoto fetch a JSON-LD context from `https://w3id.org` every time they sign or verify, the print check installs a font from Debian's package mirrors, and the first build pulls `injistack/mimoto:0.21.0` and `eclipse-temurin:21-jdk` for `ait-mimoto`, and `maven:3.9-eclipse-temurin-21`, `eclipse-temurin:21-jre` and the renderer's libraries from Maven Central for `ait-renderer`. When w3id.org is slow, a print can fail with `signature_verification_failed`; run it again.
- Free disk for the stack's five `ait-*` images (`ait-certify`, `ait-verify-ui`, `ait-vc`, `ait-renderer`, `ait-mimoto`), which are built from your clone, and for the base images they pull (`ait-mimoto` alone adds a layer of a few hundred MB).
- One stack at a time: the stack's Compose project is `vc-stack`, with fixed container names and ports.

## 1. Bring the stack up

```bash
git clone https://github.com/mosip-asia/ait-issuer-platform.git ait-transcript
cd ait-transcript
git switch feat/vc-lab-prints-like-wallet
cp .env.example .env
```

Until this work is merged into `dev`, it is on `feat/vc-lab-prints-like-wallet`, the branch the third line switches to. Once it is merged, make that line `git switch dev`, whichever branch the clone starts on.

The `.env` lines. Change these three and leave the rest as the example has them:

```
COMPOSE_FILE=compose.yaml:compose.mock.yaml
AUTH_SERVER_ISSUER=http://auth.localhost/realms/ait
AUTH_SERVER_JWKS_URL=http://auth.localhost/realms/ait/protocol/openid-connect/certs
```

- `compose.mock.yaml` adds the stand-in Keycloak (realm `ait`) and the mock Adapter, so there are made-up students to sign in.
- The two `AUTH_SERVER_*` lines make Certify trust that local Keycloak. `.env.example` sets the issuer to the dev OAuth server (and the JWKS URL to Certify's own), so Certify would publish the dev server as where a Wallet signs in, and Mimoto would send a student's login code there. The start command refuses to go on until they are set.

Then:

```bash
./scripts/deploy.sh ait --build
```

`--build` builds the images from your clone instead of pulling published ones. The print check itself is not in the `ait-vc` image: `scripts/print-check.sh` mounts `src/tools/print_check.py` from your checkout and runs it inside `ait-vc`, which supplies Python and the libraries the check imports, `pypdf` (its PDF reader) among them. So an `ait-vc` published before `pypdf` was added to `pyproject.toml` can't run it. A check that finds such an image says `FAIL setup: ... isn't in this ait-vc image: rebuild it with scripts/deploy.sh <installation> --build`.

## 2. Start Mimoto

```bash
./scripts/mimoto-up.sh
```

It is safe to run again, so retry it after any failure. It does these things in order, and each one converges:

1. Refuses, printing the two `.env` lines to set, unless Certify trusts the local Keycloak.
2. Generates Mimoto's client key once, in `deploy/ait/mimoto/` (git-ignored). Nothing secret is committed.
3. Writes Certify's live `did:key` into `.env` as `CERTIFY_DID` when `.env` holds another one: the example's placeholder, or the key `deploy.sh` read from a fresh keystore before Certify replaced it. Without the live DID every credential signs with a key nobody can resolve, and every verifier, Mimoto included, rejects it.
4. Builds the `ait-mimoto` image from this checkout (the first build takes a few minutes; a build with nothing changed takes seconds), then starts the overlay: Mimoto and its own Postgres database. The overlay passes `CERTIFY_DID` to `template-sync`, so Compose re-syncs the credential files with the live DID and recreates Certify. The VDR gains Mimoto's three files under `/templates/`: the issuers list, the trusted verifiers and the CBEFF schema ("Running it on dev", item 2). It places no template: the version folders are already there, in the checkout the local VDR serves.
5. Tells the local Keycloak's `wallet-demo` client to trust Mimoto's key, through Keycloak's admin CLI. The committed realm file is unchanged.
6. Waits until Mimoto serves its issuers list, and prints `Mimoto is up at http://mimoto.localhost/v1/mimoto`.

Mimoto has no host port; it is reached through Traefik at `http://mimoto.localhost`.

The rest of this guide uses these two. Define them in each shell you work in, from the repository root. The function names the stack's Compose files and the overlay for its own command only, so nothing leaks into a later `deploy.sh`:

```bash
compose() { COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(grep ^COMPOSE_FILE= .env | cut -d= -f2-):compose.mimoto.yaml" docker compose "$@"; }
IMAGE=ghcr.io/mosip-asia/ait-vc:$(grep ^IMAGE_TAG= .env | cut -d= -f2)
```

A Mimoto already running keeps the settings it started with: after changing `deploy/base/mimoto-*.properties`, recreate it with `compose up -d --force-recreate mimoto`.

## 3. Run the print check

```bash
./scripts/print-check.sh
```

It signs the made-up student `st120001` in at the local Keycloak, takes the transcript from Certify and prints it through Mimoto, the way Inji Web does. It prints with the version folder as it is, swapped for the check's own, taken away (that print must fail), and put back. Every check prints a `PASS` line. The run ends with `print check: PASS`, `PDFs: <folder>` and `restored the committed credential file in Certify`, in this order, and the exit status is 0. A run that ends without `print check: PASS` failed. When a step fails, the line names it (`FAIL setup`, `sign-in`, `token exchange`, `issuance`, `signature check`, `template fetch` or `PDF content`) and the exit status is 1. `setup` is a local stack that isn't ready to try, `template fetch` takes in "no manifest or template", and `PDF content` is a template that couldn't be rendered, or a wrong page.

What it proves:

- the download answers `200 application/pdf` and the student's name is on the page;
- the manifest is what prints: the swapped folder's manifest names a template and a Background under other names than a Package's, and those print at the next print, with Mimoto left running;
- the test template's course grid holds the 2 term headings and 6 course rows of `st120001`, in order, looped over `$credentialSubject.courses` (`ait-mimoto`), and every row is drawn inside the page;
- the Background is drawn at the page's full size, a font loaded through `@font-face` is embedded, and Thai text prints, typed in the template and as a claim value;
- the VDR sends `Content-Type: text/html; charset=utf-8` for the template;
- with the version folder taken away the print fails, and nothing prints in its place: `PASS template fetch (missing): with ait-transcript/v1 taken away the print fails: Mimoto answered 500 application/json: {"response":null,"errors":[{"errorCode":"RESIDENT-APP-028","errorMessage":"argument \"content\" is null"}]}`;
- with the folder put back, its own template prints again.

A killed run leaves nothing to fix: the next one puts the version folder back, and first moves whatever it finds there to `deploy/<installation>/print-check-saved/`, saying so. One check runs at a time in a checkout.

For its run the check also publishes a test copy of the checkout's credential files (`deploy/<installation>/certify/credentials/`) to the local stack. In the copy it sets a made-up Thai `notes`; everything else is the file's own. When it ends it republishes the checkout's files and recreates Certify. Two consequences:

- A credential file you published by hand from another folder (below) takes no part in the check's prints: the copy replaces it when the check starts, and the checkout's file replaces the copy when it ends. Publish yours again after the check, or copy it into the checkout's credentials folder instead (section 6).
- If the restore fails, the check exits with status 1 and prints the command that does it by hand.

The PDFs of the run are kept in a temporary folder, named on the line `PDFs: <folder>`. `original.pdf` is the print of whatever version folder the VDR held, `swapped.pdf` the print of the check's own, and `restored.pdf` the print after the folder was put back.

To see the grid, read the text of `swapped.pdf` (the `ait-vc` image has the PDF reader). Replace `<folder>` with the folder on the `PDFs:` line:

```bash
docker run --rm -v <folder>:/pdf:ro "$IMAGE" \
  python -c "from pypdf import PdfReader; print(PdfReader('/pdf/swapped.pdf').pages[0].extract_text())" \
  | grep -E '^(TERM|COURSE) '
```

It prints one `TERM | <term> | <credits> | <gpa> | <cumGpa> ;` line for each of the 2 terms and one `COURSE | <no> | <title> | <lab> | <lec> | <credits> | <grade> ;` line for each of the 6 courses, under their terms.

## 4. Swap a template

At every print Mimoto fetches `ait-transcript/v1/manifest.json` from the VDR, then the template its `components.template` names, and caches neither, so a replaced file prints at the next print with nothing restarted. The committed manifest names `template.html`:

```bash
cp my-template.html deploy/ait/vdr/templates/ait-transcript/v1/template.html
./scripts/print-check.sh
```

Copy over the file or edit it however you like: the VDR mounts the whole `templates` folder, so a replaced file is still served. To name it otherwise, or put it in a subfolder, change the path in the manifest (item 9 has the path rule). (The in-place rule, no `sed -i`, applies only to single-file bind mounts, such as the three files `compose.mimoto.yaml` adds; you don't edit those.) The VDR's nginx sends a 7-day `Cache-Control`, which Mimoto ignores; a browser or proxy in front doesn't.

The check's first print (`original`, saved as `original.pdf`) is from your template, with the check's copy of the credential file, and the check puts your version folder back after its swap. The check asserts the student's name is on the page, so a template of yours must print `fullName`. To print once with a credential file you published yourself, sign in as `st120001` (its password is in `deploy/ait/mock/keycloak-realm.json`, the stand-in realm) the way `src/tools/print_check.py` does: its `context()` and `print_once()` functions are that flow.

Git tracks the manifest and the template. To put the committed ones back (your own are discarded: keep a copy elsewhere):

```bash
git checkout -- deploy/ait/vdr/templates/ait-transcript
```

CD's `git checkout -f` does the same on a server whose VDR serves the git checkout (item 9).

**A `#macro` is the one thing a swap doesn't replace.** Mimoto's Velocity engine is shared by every print, and it registers a template's `#macro` the first time it sees that name: a later template that defines a macro of the same name prints with the first body until Mimoto restarts (run on the local stack: the second of two templates that define one macro prints the first one's body, and its own after `compose up -d --force-recreate mimoto`). Everything else in the template (markup, `#set`, loops) is read fresh at each print. When you change a macro's body, give it a new name, or recreate Mimoto.

## Fonts

Any font other than the 14 built-in ones comes in through `@font-face`, in one of two ways. Both print (run on the local stack, 2026-11-30):

- **In the template, as a `data:` URI:** `src: url("data:font/ttf;base64,...")`. VC Lab previews it, and it goes wherever the template goes. The font is then part of the template, so git no longer ignores it.
- **On the VDR, by address:** place the file under `deploy/ait/vdr/templates/fonts/` (for example `narrow.ttf`) and name it `src: url("http://vdr.localhost/templates/fonts/narrow.ttf")`. VC Lab can't preview such a template: it answers 422 naming the address (section 6). The template is also tied to the Installation the address is on, because nothing rewrites it (item 9). The print check's own template does this.

If the address can't be fetched, the print falls back to a built-in face without telling you (the built-in faces have no Thai), so check the PDF, for example with `pdffonts`, for the font you expect. Git ignores `ttf`, `otf`, `woff` and `woff2` files under an Installation's `vdr/templates/` folder, as it does Backgrounds, because a font's licence may forbid publishing it in a repository. Which fonts an organisation may publish on its own VDR is its licensing question.

## 5. Place a Background

A Background is the picture of an organisation's pre-printed paper. The platform ships none; the printed page draws it from the VDR, which makes it public. Never commit one: git ignores every `png`, `jpg` and `jpeg` under `deploy/*/vdr/templates/`.

Three things connect it, all in the version folder:

1. the picture, a PNG: locally, `deploy/ait/vdr/templates/ait-transcript/v1/background.png`. VC Lab makes that PNG from a PDF, PNG or JPEG, and its Package holds it under that name;
2. the manifest's `components.background`, the picture's path from the manifest. Mimoto hands its address to the template as `$backgroundImage`; with `null`, `$backgroundImage` is null;
3. the template, which draws `$backgroundImage` ("Template conventions").

The committed version folder has none of the three. To place all of them (`my-background.png` is any PNG; section 6 has a command that draws a made-up one, and the template is section 6's):

```bash
V=deploy/ait/vdr/templates/ait-transcript/v1
cp my-background.png $V/background.png
cp tests/fixtures/vc-lab-parity-template.html $V/template.html
cat > $V/manifest.json <<'EOF'
{"format": "vc-lab-package", "formatVersion": 1,
 "credentialConfigId": "ait-transcript", "version": "v1",
 "components": {"template": "template.html", "background": "background.png"}}
EOF
./scripts/print-check.sh
```

`original.pdf` is that print. Its images, by pixel size (the Background and the QR code):

```bash
docker run --rm -v <folder>:/pdf:ro "$IMAGE" \
  python -c "from pypdf import PdfReader; print([i.image.size for i in PdfReader('/pdf/original.pdf').pages[0].images])"
```

Certify takes no part: nothing is published, synced or restarted, and neither is Mimoto. The credential file's `display[0].background_image` is only the picture a wallet draws on the credential's card. A Background replaced at the same path prints at the next print too. One the VDR doesn't have prints without it, with no error.

Put the committed folder back:

```bash
git checkout -- deploy/ait/vdr/templates/ait-transcript
rm deploy/ait/vdr/templates/ait-transcript/v1/background.png
```

### Publish a credential file by hand

There is no publish command yet. From the repository root, with the file's folder holding all the Installation's credential files (the sync reads a folder):

```bash
mkdir -p /tmp/creds && cp deploy/ait/certify/credentials/*.json /tmp/creds/
cp my-ait-transcript.json /tmp/creds/ait-transcript.json
chmod -R a+rX /tmp/creds
compose run --rm -T -e CREDENTIALS_DIR=/test-credentials -v /tmp/creds:/test-credentials:ro template-sync
```

Nothing is restarted: once template-sync has stored the file, Certify's metadata, the next credential it signs and the next print follow it. `template-sync` keeps Certify's live DID because `.env` holds it as `CERTIFY_DID` and the overlay passes it on (steps 3 and 4 of the start command in section 2); with the placeholder every credential would fail to verify. Mimoto fetches Certify's metadata with a cache, which the local Mimoto sets to 0 so a published file shows at once; a Mimoto that was already running keeps its old setting until it is recreated.

To put the committed files back:

```bash
compose run --rm -T template-sync
```

## 6. Preview a set in VC Lab and print its Package

VC Lab (`http://lab.localhost`) previews a set (template, credential file, sample record, Background) as the PDF the Wallet prints, through its renderer (`src/renderer/`, ADR 0002). This section runs the whole loop once with a made-up set, and checks the claim: preview in VC Lab, export a Package, place its version folder on the local VDR and its credential file in Certify by hand, print from the Wallet, and compare the two PDFs' text. Run it from the repository root on the stack sections 1 and 2 started, once section 3's print check passes on it. `deploy.sh` has already started VC Lab and the renderer (`compose.yaml`).

The made-up set:

- the template `tests/fixtures/vc-lab-parity-template.html`: every claim but `notes` (the print check replaces `notes` with a Thai text for its run), the course grid from `$credentialSubject`, the Background through `$backgroundImage`, and the QR code. It loads no font by address: VC Lab's renderer loads only `data:` URIs and answers 422 naming any address, so a template like `tests/fixtures/print-check-template.html`, whose font comes from the VDR, can't preview in VC Lab;
- the committed credential file, `deploy/ait/certify/credentials/ait-transcript.json`;
- the sample: the mock Adapter's answer for the made-up student `st120001`, as Certify gets it;
- a made-up Background, drawn below.

In a browser this is the dashboard at `http://lab.localhost`: choose the four files, read the PDF ("what the Wallet prints"), then fill the credential configuration id and the version and press Export Package. The commands make the same calls:

```bash
mkdir -p /tmp/vc-lab-parity
curl -sf http://adapter.localhost/student/st120001/transcript -o /tmp/vc-lab-parity/st120001.json
docker run --rm "$IMAGE" python -c "
import sys
from PIL import Image, ImageDraw
page = Image.new('RGB', (1240, 1754), 'white')
ImageDraw.Draw(page).rectangle([0, 0, 1239, 150], fill=(210, 225, 240))
page.save(sys.stdout.buffer, 'PNG')" > /tmp/vc-lab-parity/background.png
SET=(-F template=@tests/fixtures/vc-lab-parity-template.html
     -F credential=@deploy/ait/certify/credentials/ait-transcript.json
     -F sample=@/tmp/vc-lab-parity/st120001.json
     -F background=@/tmp/vc-lab-parity/background.png)
curl -sf "${SET[@]}" http://lab.localhost/preview.pdf -o /tmp/vc-lab-parity/vclab.pdf
curl -sf "${SET[@]}" -F config_id=ait-transcript -F version=v1 \
  http://lab.localhost/api/package/export -o /tmp/vc-lab-parity/package.zip
```

`curl -sf` exits non-zero on an error status; send the same call without `-f` to read VC Lab's message. The Package holds `vdr/templates/ait-transcript/v1/{manifest.json,template.html,background.png}`, `certify/credentials/ait-transcript.json` and `sample/sample.json` (`src/vc-lab/README.md`, "The Package"). The config id has to be the credential file's `credential_config_key_id`.

Place it by hand. Locally the checkout is the VDR (`deploy/ait/vdr/templates/` is its `/templates/`) and Certify's credential folder. The version folder is copied once, and the Wallet prints what its manifest says. The credential file is in the Package as you uploaded it, byte for byte, so here it is the committed one and the copy changes nothing; with a file of your own, template-sync puts it into Certify. Nothing is restarted:

```bash
python3 -m zipfile -e /tmp/vc-lab-parity/package.zip /tmp/vc-lab-parity/package
cp -r /tmp/vc-lab-parity/package/vdr/templates/ait-transcript deploy/ait/vdr/templates/
cp /tmp/vc-lab-parity/package/certify/credentials/ait-transcript.json deploy/ait/certify/credentials/ait-transcript.json
compose run --rm -T template-sync
curl -s http://vdr.localhost/templates/ait-transcript/v1/manifest.json | jq -c .components
```

The last line prints `{"template":"template.html","background":"background.png"}`, what the Wallet prints now. Then the check command: it prints from the Wallet through `scripts/print-check.sh` and compares that print's text with VC Lab's PDF, and its last line is the one verdict:

```bash
if ./scripts/print-check.sh > /tmp/vc-lab-parity/print-check.log 2>&1; then
  docker run --rm --user "$(id -u):$(id -g)" -v /tmp/vc-lab-parity:/lab:ro \
    -v "$(sed -n 's/^PDFs: //p' /tmp/vc-lab-parity/print-check.log):/wallet:ro" "$IMAGE" python -c "
import difflib, sys
from pypdf import PdfReader
def lines(path):
    return [l.strip() for p in PdfReader(path).pages for l in (p.extract_text() or '').splitlines() if l.strip()]
lab, wallet = lines('/lab/vclab.pdf'), lines('/wallet/original.pdf')
diff = list(difflib.unified_diff(lab, wallet, 'VC Lab', 'Wallet', lineterm=''))
if not lab or not wallet:
    sys.exit('FAIL parity: a PDF has no text (VC Lab: %d lines, Wallet: %d lines)' % (len(lab), len(wallet)))
if diff:
    sys.exit('\n'.join(diff + ['FAIL parity: the texts differ']))
print(f'PASS parity: the same {len(lab)} lines of text')"
else
  grep '^FAIL' /tmp/vc-lab-parity/print-check.log
  echo "FAIL parity: the Wallet's print failed, see /tmp/vc-lab-parity/print-check.log"; false
fi
```

It ends `PASS parity: the same <n> lines of text` with exit status 0, or a `FAIL parity` line with status 1: after the lines that differ, after the print check's own `FAIL` line, or when a PDF has no text. The print check's first print, `original.pdf`, is the Package's version folder, printed with the check's copy of the Package's credential file (the same but for a Thai `notes`, section 3), Background included; when the check ends, the Package's version folder and credential file are in place again. The QR code is an image and isn't compared: VC Lab draws a placeholder.

**Proven on the local stack (2026-11-30):** `PASS parity: the same 35 lines of text`, the claims not in `display_order` in the same order in both. Both PDFs are one A4 page drawing the same two images at the same places: the Background (1240 × 1754 px) at the page's full size and the QR code (400 × 400 px). The Package's `background.png` is the uploaded PNG, byte for byte, and its template is on the VDR once.

Put the committed files back:

```bash
git checkout -- deploy/ait/vdr/templates/ait-transcript deploy/ait/certify/credentials/ait-transcript.json
rm -rf deploy/ait/vdr/templates/ait-transcript/v1/background.png /tmp/vc-lab-parity
compose run --rm -T template-sync
```

## Stop the stack

Once you're done, with "Running it on dev"'s local checks too, stop the stack and remove its volumes:

```bash
compose down -v --remove-orphans
```

## Template conventions

What Mimoto does to a credential decides how a template is written (Velocity 1.7 and iText html2pdf 5.0.3):

- **Loop over `courses` through `$credentialSubject`.** The grid comes from the structured `courses`: a list of terms, each with `term`, `credits`, `gpa`, `cumGpa` and its own `courses` (`no`, `title`, `lab`, `lec`, `credits`, `grade`). The `#else` below prints `courseList`, which arrives whole, one line per course. Only a template that is also used on upstream Mimoto needs it: there `$credentialSubject` doesn't exist and `courses` arrives as `""`:

  ```velocity
  #if($credentialSubject && $credentialSubject.courses)
  #foreach($term in $credentialSubject.courses)
  ## $!term.term, $!term.credits, $!term.gpa, $!term.cumGpa
  #foreach($c in $term.courses)
  ## $!c.no, $!c.title, $!c.lab, $!c.lec, $!c.credits, $!c.grade
  #end
  #end
  #else
  #set($courseList = "")
  #set($listed = $rowProperties.get("courseList"))
  #if($listed)#foreach($e in $listed.entrySet())#set($courseList = $e.value)#end#end
  ## one line per course: $courseList.split("\n")
  #end
  ```

  **Use quiet references (`$!c.grade`, not `$c.grade`) for every field.** A missing or null value then prints an empty cell. A plain reference to it fails the whole print on `ait-mimoto` (strict references, `src/mimoto/README.md`), and prints its own name, `$c.grade`, in the cell on upstream Mimoto. `$!` silences only a missing or null value: a variable that was never set (`$!nope`) fails the print still. `#if($x)` is fine on either. `$credentialSubject` is the claims as received, so a template that prints from it decides what shows: `ait-mimoto` doesn't mask SD-JWT disclosures or drop the face there as it does for `$rowProperties`.
- **Every claim reaches the template** as `$rowProperties` (claim to display name to text), whether or not it has a display name, ordered by the credential file's `display_order` first. A list of text is joined with `", "`. Claims `display_order` leaves out come in Certify's internal (HashMap) order, so name every claim a template loops over in `display_order`. A list of objects is `""` there, which is why the grid reads `$credentialSubject`.
- **Draw the Background inside `#if($backgroundImage)`.** Without a Background (`"background": null` in the manifest) `$backgroundImage` is null. `#if($backgroundImage)` then skips it, while a bare `$backgroundImage` fails the print: `RESIDENT-APP-028`, `Reference $backgroundImage evaluated to null when attempting to render at Credential Template[line ..., column ...]`. VC Lab's preview does the same (422).
- **A full-bleed Background needs two things.** Set `@page { margin: 0 }` and `body { margin: 0 }`, or iText's 36 pt page margin moves the image in from the edge. And wrap the layout in a page-sized `position: relative` box, with the image absolutely placed inside it. An `<img src="$backgroundImage">` placed straight in `<body>` is drawn above the page and is lost:

  ```html
  <style>
    @page { size: A4; margin: 0; }
    body { margin: 0; }
    .page { position: relative; width: 595.28pt; height: 841.89pt; }
    .background { position: absolute; left: 0; top: 0; width: 595.28pt; height: 841.89pt; }
  </style>
  <div class="page">
    #if($backgroundImage)<img class="background" src="$backgroundImage"/>#end
    <!-- layout -->
  </div>
  ```
- **`#set` with a missing claim keeps the old value on upstream Mimoto.** Velocity 1.7 leaves a variable as it was when `#set` is given null, so `#set($v = $rowProperties.get("department"))` for a claim the credential lacks leaves `$v` holding the previous claim's text: the box prints the wrong value. On `ait-mimoto` (strict references) `$v` becomes null instead, and printing it fails the print. Either way, set the variable to `""` first, as the `#set($courseList = "")` above does, and test `#if($v && $v.size() > 0)` after.
- **Place a table through a `<div>`.** iText honours `position: absolute` with `left` and `top` on a `<div>` but not on a `<table>`, which lands at the page's top left. Put the table in an absolutely placed `<div>` and leave the table static.
- **Load nothing by address.** Draw the Background with `$backgroundImage`, and put any other image or font in the template as a `data:` URI. A template that loads one by address isn't refused by the Wallet's print, but VC Lab answers 422, and the template is tied to the Installation that address is on (item 9). Mimoto sets no base URL, so an address would have to be absolute.
- **Fonts:** only the 14 standard PDF fonts are built in, so Arial and Arial Narrow fall back. Any other font, Thai included, comes through `@font-face`, as a `data:` URI or from the VDR by address: see "Fonts" above for which, and for why git ignores a font file.
- **Non-ASCII text typed into a template** needs the VDR's `charset=utf-8` ("Running it on dev"), or HTML entities. Claim values are not affected.
- **Claim values reach the template as they are, unescaped,** in both `$rowProperties` and `$credentialSubject`.
- **A template must look right without the QR.** Mimoto 0.21 draws `$qrCodeImage` only when the credential's encoded QR data is under 4096 characters, and a long transcript may pass that.

The generic template the print check uses, `tests/fixtures/print-check-template.html`, shows the grid (with its fallback and quiet references), the Background, the font and Thai working. Its loop over the claims uses plain references, so it isn't a model for a missing claim.

## Running it on dev

Thas proves the Wallet's print here; Jo sets it up on dev and decides how. These are the pieces, each with where to see it working locally. None needs a change to the SIS Adapter contract.

### 1. The image

Run `ghcr.io/mosip-asia/ait-mimoto` where a plain Mimoto would run `injistack/mimoto:0.21.0`, with the same configuration and ports and the files of item 2. It pulls without a login. A release publishes `ait-mimoto:<tag>`, since `scripts/build.sh` builds it beside `ait-certify`: CI (`.github/workflows/ci.yml`) builds and pushes the images on a `v*` tag, or on a manual dispatch, tagged with the tag or branch name.

**`v0.0.23` is the first published `ait-mimoto` with all three changes.** CI built it from commit `a3b3326` by manual dispatch, before this work reached `dev`, and published `ait-renderer:v0.0.23` (item 7) beside it. A tag from before it has the first change only: not `SecureUberspector` and strict references (item 6), and not the manifest (item 9). `:latest` moves with every publish, so run a version tag. Cutting the release that deploys this to dev is Thas's action, and dev runs that tag. A release under `v0.0.23` pushes to the same tag again.

**Deploy order: the version folder is on the VDR before the new image runs** (item 9, "Deploy order").

**Why:** Mimoto 0.21 hands every list of objects to the template as `""`, so a template can't draw the course grid by term. `ait-mimoto` also hands the template the claims as received, as `$credentialSubject`, so a template can loop over `$credentialSubject.courses` (see "Template conventions"). The SIS Adapter sends nothing new: `courses` is already in contract 0.5.0. And it prints what the version folder's manifest says, so one copy of each file on the VDR decides the print, and a credential with no version folder fails instead of printing a page nobody designed (ADR 0004).

**The image alone prints nothing:** it needs a version folder for each credential configuration the Wallet prints (item 9). The grid prints only once the folder's template uses that convention: the committed one has no `$credentialSubject` branch and prints `courseList`.

**Where the change is:** `src/mimoto/` holds the one changed file, upstream's `CredentialPDFGeneratorService.java` with each changed place marked `// ait-mimoto`, its MPL-2.0 notice and the upstream tag and commit it came from (`src/mimoto/README.md`). `docker/Dockerfile.mimoto` puts it into `injistack/mimoto:0.21.0`.

**Where to see it working:**

- The grid: section 3's print check, whose test template follows the convention. `PASS PDF content (swapped): the course grid holds 2 term headings and 6 course rows, in order` is the grid printed from `courses`, compared with the record's structured `courses`.
- The one-image swap: `compose.mimoto.yaml`'s `mimoto` service differs from a plain Mimoto only by its `image:` (and `build:`, which only the local stack uses).
- What the image adds: put upstream's `injistack/mimoto:0.21.0` in place of `ait-mimoto` (a Compose file that overrides the image), then print again:

  ```bash
  printf 'services:\n  mimoto:\n    image: injistack/mimoto:0.21.0\n' > /tmp/upstream-mimoto.yaml
  COMPOSE_PATH_SEPARATOR=: COMPOSE_FILE="$(grep ^COMPOSE_FILE= .env | cut -d= -f2-):compose.mimoto.yaml:/tmp/upstream-mimoto.yaml" \
    docker compose up -d --no-build --force-recreate mimoto
  until curl -sf -o /dev/null http://mimoto.localhost/v1/mimoto/issuers; do sleep 5; done
  ./scripts/print-check.sh
  ```

  The check ends `FAIL template fetch: Mimoto answered 500 application/json: {"response":null,"errors":[{"errorCode":"RESIDENT-APP-028","errorMessage":"Cannot invoke \"String.length()\" because \"<parameter1>\" is null"}]}`: upstream reads no manifest. It asks the VDR for a template under a fixed name and then for a fallback, and finds neither. Put `ait-mimoto` back with `./scripts/mimoto-up.sh`.

### 2. The files Mimoto reads

The local overlay hands Mimoto these files. On dev each one goes where Mimoto reads it.

| Repository file | Where Mimoto reads it | What dev changes |
|---|---|---|
| `deploy/base/mimoto-bootstrap.properties` | `/home/mosip/mimoto-bootstrap.properties` (`SPRING_CLOUD_BOOTSTRAP_LOCATION`) | Nothing: the template address comes from the environment variable in step 3. |
| `deploy/base/mimoto-default.properties` | `/home/mosip/mimoto-default.properties` (`SPRING_CONFIG_LOCATION`, `SPRING_CONFIG_NAME=mimoto`) | Its local addresses: `keycloak.internal.url` and `keycloak.external.url` (`http://auth.localhost`), `mosip.inji.web.url` (`http://wallet.localhost`), `mosip.security.origins`, and `mosip.api.public.url`. The Certify metadata cache is 0 here; see step 5. |
| `deploy/base/mimoto_init.sql` | Mimoto's own Postgres, as an init script (database `inji_mimoto`) | Nothing. |
| `deploy/<installation>/vcga/issuers.json` | `<VDR>/templates/mimoto-issuers-config.json` | Dev's issuer and OAuth addresses. |
| `deploy/base/vcga/trusted-verifiers.json` | `<VDR>/templates/mimoto-trusted-verifiers.json` | Nothing. |
| `deploy/base/mosip-cbeff.xsd` | `<VDR>/templates/mosip-cbeff.xsd` (Mimoto stops at startup without it) | Nothing. |
| The client keystore, `deploy/<installation>/mimoto/oidckeystore.p12` (made by `mimoto-up.sh`, never committed) | `/home/mosip/certs/oidckeystore.p12` | Dev's own key, password in `oidc_p12_password`, trusted by dev's OAuth client for the Wallet. |

`mimoto-default.properties` keeps `mosip.openid.htmlTemplate=credential-template.html`, the setting upstream names its fallback template in: Mimoto doesn't start without the setting. No such file is needed, because `ait-mimoto` never asks for it. The templates and Backgrounds are not in this table: they are in the version folders, item 9.

The rest of the container's environment is in `compose.mimoto.yaml`, the `mimoto` service. On dev, its passwords (`oidc_p12_password`, Postgres) are dev's own.

**Where to see it working:** `compose.mimoto.yaml` mounts each file. Locally the three VDR files land on empty, git-ignored files that `mimoto-up.sh` creates first, because Docker can't create a file inside the VDR's read-only `templates` mount.

### 3. The template address: one environment variable

```
CONFIG_SERVER_FILE_STORAGE_URI=<VDR>/templates/
```

With the trailing `/`. It overrides `config.server.file.storage.uri` in the bootstrap file, and `spring.cloud.config.uri` and `mosip.kernel.xsdstorage-uri` follow it, so Mimoto reads the version folders (item 9) and the files in step 2 from the VDR. The Background's address is under it too: Mimoto joins this address, the credential configuration id, the version and the path the manifest gives. Template-sync's `VDR_BASE_URL` plays no part in finding them: it rewrites the local addresses in the credential files. Mimoto fetches the manifest and the template at every print and keeps neither, so one replaced on the VDR prints at the next print with no restart. The one exception is a changed `#macro` body (section 4).

**Proven on the local stack (2026-11-30):** with the bootstrap file pointing at an address that serves nothing, Mimoto exits at startup, asking for `nothing-here/mosip-cbeff.xsd`. With the same file and the variable set, Mimoto asks `/templates/` for the manifest, the template, the issuers list and the schema, asks `/nothing-here/` for nothing, and the print check passes. With the variable spelled `http://vdr.localhost/templates/./`, `$backgroundImage` is `http://vdr.localhost/templates/./ait-transcript/v1/background.png`.

**Where to see it working:** the VDR's access log after a print (`docker compose logs vdr`) shows Mimoto's `GET /templates/ait-transcript/v1/manifest.json` and the template it names, each 200, beside `mimoto-issuers-config.json` and `mosip-cbeff.xsd`. The local stack doesn't set the variable: its address is in the bootstrap file, and `compose exec mimoto grep ^config.server.file.storage.uri /home/mosip/mimoto-bootstrap.properties` prints `config.server.file.storage.uri=http://vdr.localhost/templates/`. Where a deployment sets it, `printenv CONFIG_SERVER_FILE_STORAGE_URI` in Mimoto's container prints it.

### 4. `charset=utf-8` on the VDR's `/templates/`

The VDR's `/templates/` block carries `charset utf-8;` in `deploy/base/vdr-nginx.conf`. Without it Mimoto reads the template as ISO-8859-1 and Thai typed into it prints as `à¸ à¸²à¸©à¸²...`. Claim values aren't affected.

**Where to see it working:** `curl -I http://vdr.localhost/templates/ait-transcript/v1/template.html` answers `Content-Type: text/html; charset=utf-8`; the JSON files, the manifest among them, and the schema keep their types.

### 5. Short caches

A proxy or CDN between Mimoto and the VDR may honour the VDR's 7-day `Cache-Control` and serve an old manifest, template or Background. Mimoto also caches Certify's metadata, 60 minutes by default (`cache.credential-issuer.wellknown.expiry-time-in-min`), so a credential file stored again (its display names and their order) may not show in the print until then. The local Mimoto sets it to 0. A Background doesn't wait for that cache: it comes from the manifest, not from Certify.

On dev, serve `/templates/` with no cache (`Cache-Control: no-cache`), or a few minutes at most, and set Mimoto's Certify metadata cache (`cache.credential-issuer.wellknown.expiry-time-in-min`) to 0. Dev is for seeing a template change at the next print, and only a few people use it.

**Where to see it working:** section 4 (a replaced template prints at the next print), section 5 (the same for a Background), and "Publish a credential file by hand" (the same for a credential file, with the cache at 0).

### Where Mimoto looks for the template and the Background

In the credential configuration's version folder, under the address in item 3: `<VDR>/templates/<credential configuration id>/v1/manifest.json`, then the template and the Background that manifest names. Nowhere else: not under a name at the top of `/templates/`, and not in the credential file. Item 9 is the layout, and how a deployment places the files is its own choice.

### 6. `ait-mimoto` runs templates with `SecureUberspector` and strict references

`ait-mimoto`'s second change: its print step runs Velocity with `SecureUberspector` and `runtime.references.strict` (`src/mimoto/README.md`). Nothing to configure: it is in the image from `v0.0.23` on (item 1).

**Why:** Mimoto runs whatever template the VDR holds, inside the container that holds the Wallet's client key and its database password. `SecureUberspector` refuses method calls on Java's reflection and system classes, and strict references make the refusal an error, so a template with `$x.getClass().forName("java.lang.Runtime")` fails to print. Strict references also fail a print on a reference Velocity can't resolve, such as a typo (`$credentialSubject.nmae`), where upstream Mimoto prints the reference's text: better no PDF than a wrong one. VC Lab's renderer runs the same settings for the print template, so such a template answers 422 in the preview as it fails in the Wallet. The renderer maps the credential file's `vc_template` with them too, while Certify, which runs it at issuance, has neither: a `vc_template` that calls such a method, or names a key the record lacks, answers 422 in the preview while Certify signs it (`src/renderer/README.md`, "Where it differs from Certify"). `SecureUberspector` is a second layer only: Velocity 1.7 has a known bypass (CVE-2020-13936), see item 10.

**Where to see it working:** put a template with a typo, or one that uses reflection, in the version folder and run the check. Its first print fails with `FAIL PDF content`, naming the reference:

```bash
cat > deploy/ait/vdr/templates/ait-transcript/v1/template.html <<'EOF'
<html><body>
#foreach($e in $rowProperties.get("fullName").entrySet())<p>$e.value</p>#end
<p>TYPO: $credentialSubject.nmae</p>
</body></html>
EOF
./scripts/print-check.sh
git checkout -- deploy/ait/vdr/templates/ait-transcript
```

**Proven on the local stack (2026-11-30):** this block ended with `FAIL PDF content: Mimoto answered 500 application/json`, error `RESIDENT-APP-028`, `Reference $credentialSubject.nmae evaluated to null when attempting to render at Credential Template[line 3, column 10]`. With `<p>REFLECT: $credentialSubject.getClass().forName("java.lang.Runtime")</p>` as line 3 instead, it ended the same way with `Object 'java.lang.Class' does not contain method forName(java.lang.String) at Credential Template[line 3, column 43]`. On the same stack the committed transcript template gave `print check: PASS` before and after.

### 7. VC Lab's renderer

VC Lab previews through its own service, the renderer (`src/renderer/README.md`, ADR 0002). It is a separate container beside VC Lab, never the Wallet's `ait-mimoto`:

- **Image:** `ghcr.io/mosip-asia/ait-renderer:<tag>`, built from `docker/Dockerfile.renderer` by `scripts/build.sh` beside the other images. It is first published as `v0.0.23` (item 1), and GHCR serves that tag without a login (checked 2026-12-01). The release in item 1 publishes it under the tag dev deploys.
- **It must exist before dev starts VC Lab.** CD runs `scripts/deploy.sh <installation> --tag <tag>`, which pulls with `--ignore-pull-failures` and then starts the stack. `compose.yaml` gives the renderer a `build:` from `src/renderer`, which CD's sparse checkout (`deploy/<installation>`, `deploy/base`, `scripts`, `docker`) doesn't hold, and VC Lab `depends_on` the renderer. So without `ait-renderer:<that tag>` on GHCR, starting VC Lab on dev fails.
- **Which Compose file:** VC Lab and the renderer are defined only in the root `compose.yaml`, which also `include`s every modular file (database, Certify, Verify, web Wallet, trust, Traefik). Dev's `COMPOSE_FILE` as `compose.traefik-tls.yaml` and the [day-0 guide](./day-0-deployment.md) show it is the modular list without `compose.yaml`, so it starts neither. Adding `compose.yaml` to that list (or using `compose.yaml:compose.traefik-tls.yaml`) starts both, and also the trust services, `vdr` and `vcga`, which that list leaves out (checked with `docker compose config --services`, 2026-11-30). Which form dev uses is Jo's call.
- **Port:** 8080 inside the container: `compose.yaml`'s `RENDERER_URL` (`http://renderer:8080`) and the renderer's healthcheck both name 8080, so keep it. No host port and no Traefik route: only VC Lab calls it.
- **Environment:** none. No secrets, no volumes, no database. VC Lab finds it through its own `RENDERER_URL`, the one variable `compose.yaml` gives VC Lab; VC Lab reads nothing else from its environment but `PORT` and `HOST`, and mounts none of the Installation's folders.
- **Network:** one network marked `internal: true`, shared with VC Lab alone (`renderer-network` in `compose.yaml`, `vc-stack-renderer-net` when the project is `vc-stack`). VC Lab joins it and the project's default network; the renderer joins only it, so it has no route out and nothing but VC Lab reaches it. Because VC Lab is on two networks, its label `traefik.docker.network=${COMPOSE_PROJECT_NAME}_default` tells Traefik which one to reach it on: on dev, Traefik has to be on that network, or the label has to name Traefik's.
- **Container limits** (`compose.yaml`): read-only filesystem, all capabilities dropped, `no-new-privileges`, 1 GB of memory, at most 128 tasks, `restart: unless-stopped`; the image fixes a 640 MB heap and runs as uid 1000.

**Why:** VC Lab runs any template a visitor uploads, and the renderer's Velocity has the same known bypass as Mimoto's (item 10). So the container is the boundary: no secrets, no files of the platform, and no route anywhere. What it does hold is each visitor's set while that visitor's render runs, the Background included, and a template that uses the bypass runs inside the same JVM as other visitors' renders: it can read what they send while it runs, or change state that later calls see (`src/renderer/README.md`, "Limits").

**Where to see it working:** section 6's preview. `docker network inspect vc-stack-renderer-net --format '{{.Internal}} {{range .Containers}}{{.Name}} {{end}}'` prints `true` and the two containers, `vc-lab` and the renderer.

### 8. VC Lab is public, with no login

VC Lab has no login. On dev, whoever reaches its host (`TRAEFIK_VCLAB_RULE`, ``Host(`lab.localhost`)`` locally) can preview any template through the renderer and upload a Background. VC Lab keeps nothing between calls: the set lives in the visitor's browser, and no endpoint hands a set back, so through VC Lab itself visitors don't see each other's files. That holds while templates stay inside Velocity's limits. A visitor whose template uses the Velocity 1.7 bypass runs code in the renderer, which holds each visitor's set, Background included, while it renders it, and can change state that later renders see (item 7). So a confidential Background is exposed to whoever else can reach VC Lab. A request may carry 20 MB. Not hardened, by the spec's choice: pixel limits on a Background, a render timeout and a sandboxed quick view. (Export Package checks the config id and the version, and Load Package those and a Package's size, layout and paths.) Whether dev exposes VC Lab publicly, behind a network only staff reach, or not at all, is Jo's decision.

**Where to see it working:** `curl -s http://lab.localhost/health` answers without any credential, and `http://lab.localhost` opens the dashboard.

### 9. Placing a Package

VC Lab publishes nothing: a person copies a Package's files, as section 6 does locally. Placing is a plain copy, so any static file server can be the VDR, and how it is done (and replaced, and rolled back) is the deployment's choice. Nothing checks the files after VC Lab.

**The layout.** Under `<VDR>/templates/`, the address in item 3:

```
templates/
├── mimoto-issuers-config.json         item 2
├── mimoto-trusted-verifiers.json      item 2
├── mosip-cbeff.xsd                    item 2
└── ait-transcript/                    a credential configuration id
    └── v1/                            its version folder
        ├── manifest.json
        ├── template.html
        └── background.png             only if the manifest names one
```

| File | What it is for | Who reads it |
|---|---|---|
| `manifest.json` | Says where the template and the Background are | Mimoto, at every print |
| the template (`template.html` in a Package) | The page's layout | Mimoto, at every print |
| the Background (`background.png` in a Package) | The picture under the layout | Mimoto, at every print of a template that draws `$backgroundImage` |
| the three files above the folder | Item 2 | Mimoto |

Certify, the Verifier and VC Lab read none of them there. A font a template loads by address is a file of its own on the VDR ("Fonts").

```json
{"format": "vc-lab-package", "formatVersion": 1,
 "credentialConfigId": "ait-transcript", "version": "v1",
 "components": {"template": "template.html", "background": "background.png"}}
```

- **The path rule.** Both paths are relative to the manifest and stay inside the version folder: lower-case letters, digits, `_` and `-`, subfolders allowed, ending in `.html` for the template and `.png` for the Background (`^[a-z0-9_-]+(/[a-z0-9_-]+)*\.(html|png)$`). No `..`, no space, no address. VC Lab refuses anything else at Export and Load; Mimoto checks nothing, so a manifest written by hand has to keep the rule.
- **No Background is `"background": null`.** The key is always there: without it the print fails.
- **The Background comes only from the manifest.** The credential file's `display[0].background_image` is the wallet's card picture and is never printed, so an organisation can have one without the other.
- **The folder's names.** The first is the credential file's `credential_config_key_id`; Export Package refuses another. The second is `v1`: `ait-mimoto` reads no other version for now, so export as `v1`.
- **Every credential configuration the Wallet prints needs its own version folder.** Without one its print fails (`RESIDENT-APP-028`). Git ships the transcript's only, with no Background; any other is made in VC Lab and placed.

**Placing one:**

- `vdr/templates/<config id>/<version>/` to the VDR's `/templates/<config id>/<version>/`, once;
- `certify/credentials/<config id>.json` into the folder template-sync reads, which `compose.certify.yaml` mounts from the checkout's `deploy/<installation>/certify/credentials/`; then template-sync runs. Nothing is restarted: Certify serves the stored file at once, and Mimoto sees its metadata after its own cache (item 5). A file that didn't change needs neither;
- `sample/` is not deployed.

A Package is not tied to one Installation (ADR 0003). The manifest names no address. The credential file keeps the local addresses (`http://vdr.localhost`, `http://cdn.localhost`), and template-sync rewrites them to the Installation's `VDR_BASE_URL` when it stores the file in Certify. A template's addresses are rewritten nowhere, so a template meant for a Package loads nothing by address: it draws the Background through `$backgroundImage` and holds any other image or font as a `data:` URI. VC Lab refuses one that loads an address (422, naming it). The Wallet's print doesn't: it fetches the address, and when it can't, as on an Installation whose VDR is another host, it prints with a built-in font or without the image, and with no error (run on the local stack, 2026-11-30).

**Deploy order.** Two things, both about the switch to an `ait-mimoto` image that reads the manifest:

- The version folder is on the VDR before the new image runs, or every print fails until it is.
- The same change deletes the template Mimoto used to read, under its fixed name at the top of `templates/`, and the fallback. So where the VDR serves the git checkout, the deploy that brings the version folder also takes those away, and a Mimoto still on the old image fails to print from then until its image is replaced. (Run locally, 2026-11-30: an `ait-mimoto` without the manifest change, beside this checkout, answers 500 `RESIDENT-APP-028`, its requests for both old names getting 404.)

**Whether a hand placement lasts.** Certify's credentials folder is the deployed git checkout (`compose.certify.yaml` mounts `deploy/<installation>/certify/credentials`), and CD runs `git checkout -q -f <commit>` then `deploy.sh`, whose template-sync stores the committed credential file again. So a tracked credential file replaced by hand on dev lasts until the next deploy. To last, it goes into the repository and reaches dev through CD. **Unconfirmed, until Jo answers:** whether dev's VDR serves the git checkout too, as the local one does (`compose.trust.yaml` mounts `deploy/<installation>/vdr/templates`). Where it does, the same goes for the tracked files of a version folder (the transcript's `manifest.json` and `template.html`): CD puts the committed ones back, and what is untracked stays, such as another configuration's whole folder. A `background.png` stays too, but the committed manifest that comes back says `null`, so it no longer prints.

**What the committed files give a Package.** The committed version folder and credential file print a transcript with no Background and no grid: the manifest's `background` is `null`, and the template draws `$logoUrl`, not `$backgroundImage`, and has no `$credentialSubject` branch. A Package exported from that template with a Background holds the PNG and names it in its manifest, and still prints no Background in the Wallet: it prints the issuers list's logo instead, which VC Lab's preview leaves out (`$logoUrl` is empty there: the logo belongs in the Background). So besides the version folder a deployment needs a template that draws `$backgroundImage` ("Template conventions"), as section 6's parity template does. The demo template's other calls (`$rowProperties.get`, `size()`, `entrySet()`) are ones `SecureUberspector` allows.

**Where to see it working:** section 6. Its `jq` line shows the manifest the VDR serves, and its print check prints the Package's version folder, from the one copy placed.

### 10. Write access to the templates and credential files is control of the Wallet's printer and of issuance

Two folders hold code that runs:

- **The VDR's templates folder.** Mimoto fetches the manifest and the template it names from `<VDR>/templates/` at every print and runs the template, on Velocity 1.7. `SecureUberspector` (item 6) has a known bypass in that version (CVE-2020-13936), so whoever can write a template there can run code inside Mimoto, beside the Wallet's client key and database password.
- **Certify's credentials folder.** A credential file's `vc_template` runs in Certify's Velocity 1.7 at every issuance, without `SecureUberspector` at all, so whoever can change a credential file can run code inside Certify, beside its signing key, and decide what it signs.

Only the organisation's admins may write either. Certify's folder is the deployed git checkout (item 9), so "who may write" means who can merge to the branch dev deploys and who can run CD, besides anyone with a shell on the host. Whether the same holds for dev's VDR is unconfirmed until Jo says how it is served. VC Lab never writes to either. Upgrading Velocity is a separate change.

**Where to see it working:** section 4: a template replaced on the VDR prints at the next print, with Mimoto left running. "Publish a credential file by hand": a credential file is what Certify signs once template-sync has run.

## When something fails

| What you see | Cause |
|---|---|
| `mimoto-up: refused: Certify must trust the local Keycloak` | The two `AUTH_SERVER_*` lines, or a variable exported in the shell (it wins over `.env`). |
| `FAIL setup: ... isn't in this ait-vc image` | The image is older than this branch: `./scripts/deploy.sh ait --build`. |
| `mimoto-up.sh` stops while building `ait-mimoto` | The build pulls `injistack/mimoto:0.21.0` and `eclipse-temurin:21-jdk` and installs `zip` from Debian's mirrors: check the network and Docker's free disk, then run it again. |
| `deploy.sh --build` stops while building `ait-renderer` | The build pulls `maven:3.9-eclipse-temurin-21` and `eclipse-temurin:21-jre` from Docker Hub and the renderer's libraries from Maven Central: check the network and Docker's free disk, then run it again. |
| `FAIL template fetch: the VDR answers 404 for /templates/mimoto-...` | `./scripts/mimoto-up.sh` has never run on this checkout, so the files the VDR serves for Mimoto aren't there: run it. |
| `FAIL setup: Mimoto's issuers list answered ...` | Mimoto isn't running (stopped, or the stack was brought down and only `deploy.sh` ran again). The three Mimoto files stay on the VDR as empty files once `mimoto-up.sh` has run, so the VDR still answers 200 and the check gets as far as asking Mimoto: run `./scripts/mimoto-up.sh`. |
| `FAIL template fetch: the VDR answers 404 for /templates/ait-transcript/v1/manifest.json` | The version folder isn't on the VDR: place it (item 9), or get the committed one back with `git checkout -- deploy/ait/vdr/templates/ait-transcript`. |
| A print answers 500 `RESIDENT-APP-028` with `argument "content" is null` | The credential configuration has no version folder on the VDR, or the folder has no `manifest.json`. |
| A print answers 500 `RESIDENT-APP-028` with `"String.length()" because "<parameter1>" is null` | The manifest names a template the VDR doesn't have, or an empty one. Or Mimoto is upstream's `injistack/mimoto:0.21.0` or an `ait-mimoto` from before the manifest, which looks for another name: run `./scripts/mimoto-up.sh`, which recreates it from the built image. |
| A print answers 500 `RESIDENT-APP-028` with `because "background" is null` | The manifest has no `background` key: a manifest for no Background says `null` (item 9). |
| A print answers 400 with `Unexpected character ('<'` | The VDR serves a web page where the manifest should be. |
| `FAIL signature check ... signature_verification_failed` | Certify's rows hold a DID other than the key it signs with (run `./scripts/mimoto-up.sh`), or w3id.org was slow or unreachable. |
| `FAIL token exchange ... invalid_request` | The local Keycloak doesn't trust Mimoto's key: run `./scripts/mimoto-up.sh`. |
| The PDF shows Thai as garbage | The VDR doesn't send `charset=utf-8` ("Running it on dev", item 4). |
| `FAIL PDF content: Mimoto answered 500 ... RESIDENT-APP-028` with `evaluated to null`, `has not been set` or `does not contain method` | The template has a reference Velocity can't resolve (a typo, a field that is null, a variable never set, `$backgroundImage` with no Background) or a call `SecureUberspector` refuses; the message names its line and column. Fix the reference, or write `$!c.grade` for a field that may be missing, or draw the Background inside `#if($backgroundImage)` ("Template conventions", item 6). |
| The Background doesn't print, and nothing failed | The manifest says `null`, the template doesn't draw `$backgroundImage`, or the VDR doesn't have the file the manifest names. |
| A hand-published credential file is gone | A print check ended and put the committed files back: publish it again. |
| A change to `mimoto-*.properties` has no effect | Mimoto keeps its settings until it is recreated (section 2). |
| A swapped template prints with an old macro body | Mimoto registers a `#macro` once; rename it or recreate Mimoto (section 4). |
| A VC Lab call in section 6 exits with `curl: (22) ... 409` | The set lacks a file: the call's own answer (without `-f`) names it. |
| `... 400` from VC Lab | A file isn't what its slot takes (the Background must be a PNG), Export's config id or version breaks its rule (item 9), or the config id isn't the credential file's `credential_config_key_id`: the answer says which. |
| `... 422` from VC Lab | The template or the mapping fails in the renderer, or the template loads an address other than a `data:` URI (a font, or the Background's VDR address: draw the Background with `$backgroundImage`): the answer names the line or the address. |
| `... 502` or `503` from VC Lab | The renderer isn't running (`docker compose ps renderer`), or VC Lab has no `RENDERER_URL`. |
| `FAIL setup: couldn't read ait-transcript from Certify's metadata` | Certify is down or still starting: wait until `http://issuer.localhost/.well-known/openid-credential-issuer` answers, then run the check again. |
| Section 6's `jq` line prints `"background":null` | The VDR serves the committed version folder: the Package's wasn't copied over it. |
| `FAIL parity: the texts differ` | VC Lab's renderer and `ait-mimoto` print differently: the lines after it show where. The renderer is a copy of `ait-mimoto`'s print code that nothing keeps in step (ADR 0002); compare the two after either changes. |
